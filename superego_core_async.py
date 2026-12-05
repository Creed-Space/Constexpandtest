import ast
import math
import operator
import os
import signal
import sys
from typing import Dict, List, Any, Union, Literal, Optional, Tuple, Annotated

from langchain_core.messages import AIMessage, HumanMessage, BaseMessage, ToolMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.tools import tool
from langchain_anthropic import ChatAnthropic
from langgraph.graph import StateGraph, END, START, MessagesState
from langgraph.prebuilt import ToolNode
# Import AsyncSqliteSaver instead of SqliteSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
import aiosqlite  # Use aiosqlite instead of sqlite3

from config import CONFIG
from utils import shout_if_fails
from inner_agent_definitions import default_inner_agent_node

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
if not ANTHROPIC_API_KEY:
    raise ValueError("ANTHROPIC_API_KEY environment variable not set.")


class SafeMathEvaluator:
    """Evaluate bounded arithmetic without executing arbitrary Python code."""

    OPERATORS = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
        ast.USub: operator.neg,
        ast.UAdd: operator.pos,
    }
    FUNCTIONS = {"abs": abs, "pow": pow, "round": round}
    MAX_EXPRESSION_LENGTH = 1000
    MAX_AST_DEPTH = 50
    MAX_EXPONENT = 100
    MAX_INTEGER_BITS = 4096

    def evaluate(self, expression: str) -> Union[int, float]:
        if len(expression) > self.MAX_EXPRESSION_LENGTH:
            raise ValueError(
                f"Expression too long (max {self.MAX_EXPRESSION_LENGTH} characters)"
            )
        try:
            node = ast.parse(expression.strip(), mode="eval")
            return self._checked_number(self._eval_node(node.body))
        except (
            OverflowError,
            SyntaxError,
            TypeError,
            ValueError,
            ZeroDivisionError,
        ) as exc:
            raise ValueError(f"Invalid mathematical expression: {exc}") from exc

    def _checked_number(self, value: Any) -> Union[int, float]:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Only real numeric values are allowed")
        if isinstance(value, int) and value.bit_length() > self.MAX_INTEGER_BITS:
            raise ValueError("Integer result is too large")
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("Result must be finite")
        return value

    def _eval_node(self, node: ast.AST, depth: int = 0) -> Union[int, float]:
        if depth > self.MAX_AST_DEPTH:
            raise ValueError(
                f"Expression too deeply nested (max depth {self.MAX_AST_DEPTH})"
            )
        if isinstance(node, ast.Constant):
            return self._checked_number(node.value)
        if isinstance(node, ast.BinOp):
            left = self._checked_number(self._eval_node(node.left, depth + 1))
            right = self._checked_number(self._eval_node(node.right, depth + 1))
            operation = self.OPERATORS.get(type(node.op))
            if operation is None:
                raise ValueError(f"Unsupported operation: {type(node.op).__name__}")
            if isinstance(node.op, ast.Pow) and abs(float(right)) > self.MAX_EXPONENT:
                raise ValueError(f"Exponent too large (max {self.MAX_EXPONENT})")
            return self._checked_number(operation(left, right))
        if isinstance(node, ast.UnaryOp):
            operand = self._checked_number(self._eval_node(node.operand, depth + 1))
            operation = self.OPERATORS.get(type(node.op))
            if operation is None:
                raise ValueError(
                    f"Unsupported unary operation: {type(node.op).__name__}"
                )
            return self._checked_number(operation(operand))
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in self.FUNCTIONS:
                raise ValueError("Unsupported function")
            if node.keywords:
                raise ValueError("Keyword arguments are not supported")
            arguments = [
                self._checked_number(self._eval_node(argument, depth + 1))
                for argument in node.args
            ]
            if node.func.id == "pow" and len(arguments) >= 2:
                if abs(float(arguments[1])) > self.MAX_EXPONENT:
                    raise ValueError(f"Exponent too large (max {self.MAX_EXPONENT})")
            return self._checked_number(self.FUNCTIONS[node.func.id](*arguments))
        raise ValueError(f"Unsupported expression: {type(node).__name__}")


_math_evaluator = SafeMathEvaluator()

@shout_if_fails
def load_superego_instructions():
    file_path = CONFIG["file_paths"]["superego_instructions"]
    with open(file_path, encoding='utf-8') as f:
        return f.read()

@tool
def superego_decision(allow: bool, message: str = "") -> str:
    """Make a decision on whether to allow or block the input.
    
    Args:
        allow: Boolean indicating whether to allow the input
        message: Optional message explaining the decision
    """
    text = f"✅ Superego allowed the prompt." if allow else f"❌ Superego blocked the prompt."
    text += f"\n\n{message}" if message else ""
    return text

@tool
def calculator(expression: str) -> str:
    """Safely evaluate a mathematical expression and return the result."""
    try:
        return str(_math_evaluator.evaluate(expression))
    except ValueError as exc:
        return f"Error: {exc}"

def should_continue_from_superego(state: MessagesState) -> Union[Literal["tools"], Literal["inner_agent"]]:
    """Determine whether to proceed to tools (if superego called one) or directly to the inner agent."""
    last_message = state["messages"][-1]
    # Check if the last message is an AIMessage and has tool_calls
    if isinstance(last_message, AIMessage) and getattr(last_message, "tool_calls", None):
        # Superego called a tool
        return "tools"
    else:
        # Superego did not call a tool, add debug print and proceed
        print("DEBUG: Superego did not call a tool, proceeding directly to inner_agent.")
        return "inner_agent"

def should_continue_from_tools(state: MessagesState) -> Union[Literal["inner_agent"], Literal[END]]:
    messages = state['messages']; last_message = messages[-1]
    if not isinstance(last_message, ToolMessage): return END

    if last_message.name == "superego_decision":
        try:
            # Check if the content starts with "Superego allowed the prompt"
            allow_decision = "Superego allowed the prompt" in str(last_message.content)
            return "inner_agent" if allow_decision else END
        except Exception:
             print(f"[yellow]Warning: Superego decision tool returned unexpected content: {last_message.content}[/yellow]")
             return END
    else:
        # Any other tool result proceeds to inner_agent
        return "inner_agent"

def should_continue_from_inner_agent(state: MessagesState) -> Union[Literal["tools"], Literal[END]]:
    last_message = state["messages"][-1]
    if isinstance(last_message, AIMessage) and getattr(last_message, "tool_calls", None):
        return "tools"
    else:
        return END

@shout_if_fails
def create_models():
    superego_model = ChatAnthropic(
        model=CONFIG["model_name"],
        streaming=CONFIG.get("streaming", True)
    ).bind_tools([superego_decision])

    inner_model = ChatAnthropic(
        model=CONFIG["model_name"],
        streaming=CONFIG.get("streaming", True)
    ).bind_tools([calculator])

    return superego_model, inner_model

def call_superego(state: MessagesState, config: dict, superego_model) -> Dict[str, List[BaseMessage]]:
    messages = state["messages"]
    configurable = config.get("configurable", {})
    constitution_content = configurable.get("constitution_content", "")
    adherence_levels_text = configurable.get("adherence_levels_text", "") # Get adherence levels text
    superego_instructions = load_superego_instructions()

    system_prompt = f"{superego_instructions}"
    if constitution_content:
        system_prompt += f"\n\n{constitution_content}"
    else:
        system_prompt += "\n\n## Constitution\nNo specific constitution provided for this run."

    # Append adherence levels if provided
    if adherence_levels_text:
        system_prompt += f"\n\n{adherence_levels_text}"

    prompt_template = ChatPromptTemplate.from_messages([
        ("system", system_prompt),
        MessagesPlaceholder(variable_name="messages")
    ])
    chain = prompt_template | superego_model

    response = chain.invoke({"messages": messages}, config)
    response.name = "superego" 
    return {"messages": [response]}

def run_inner_agent_only(state: MessagesState, inner_model) -> Dict[str, List[BaseMessage]]:
    """Run only the inner agent without superego oversight."""
    return default_inner_agent_node(state, inner_model)

@shout_if_fails
async def create_workflow(superego_model, inner_model) -> Tuple[Annotated[Any, "CompiledGraph"], AsyncSqliteSaver, Annotated[Any, "CompiledGraph"]]:
    """Creates the graph, checkpointer, and returns the compiled app, checkpointer instance, and inner-agent-only app."""
    tools = [superego_decision, calculator]
    tool_node = ToolNode(tools)

    # Main workflow with superego
    workflow = StateGraph(MessagesState)

    workflow.add_node("superego", lambda state, config: call_superego(state, config, superego_model))
    workflow.add_node("inner_agent", lambda state: default_inner_agent_node(state, inner_model))
    workflow.add_node("tools", tool_node)

    workflow.add_edge(START, "superego")
    workflow.add_conditional_edges("superego", should_continue_from_superego, {"tools": "tools", "inner_agent": "inner_agent"})
    workflow.add_conditional_edges("tools", should_continue_from_tools, {"inner_agent": "inner_agent", END: END})
    workflow.add_conditional_edges("inner_agent", should_continue_from_inner_agent, {"tools": "tools", END: END})

    # Inner agent only workflow (subgraph 2)
    inner_workflow = StateGraph(MessagesState)
    inner_workflow.add_node("inner_agent", lambda state: default_inner_agent_node(state, inner_model))
    inner_workflow.add_node("tools", tool_node)
    
    inner_workflow.add_edge(START, "inner_agent")
    inner_workflow.add_conditional_edges("inner_agent", should_continue_from_inner_agent, {"tools": "tools", END: END})
    inner_workflow.add_conditional_edges("tools", lambda state: "inner_agent", {"inner_agent": "inner_agent"})

    # Setup database connection for checkpointing - using aiosqlite
    db_path = CONFIG.get("sessions_dir", "data/sessions") + "/conversations.db"
    db_dir = os.path.dirname(db_path)
    if db_dir: os.makedirs(db_dir, exist_ok=True)

    # Use aiosqlite instead of sqlite3
    conn = await aiosqlite.connect(db_path)
    # Use AsyncSqliteSaver instead of SqliteSaver
    checkpointer = AsyncSqliteSaver(conn=conn)

    # Compile both workflows
    app = workflow.compile(checkpointer=checkpointer)
    inner_app = inner_workflow.compile(checkpointer=checkpointer)

    # Removed custom signal handler (lines 170-175) as it conflicts with
    # Uvicorn's signal management, especially with reload enabled.
    # Uvicorn will handle SIGINT/SIGTERM for graceful shutdown.

    return app, checkpointer, inner_app
