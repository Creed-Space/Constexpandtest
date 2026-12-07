import ast
import math
import operator
import os
from typing import Annotated, Any, Dict, List, Literal, Tuple, Union

import aiosqlite
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from config import CONFIG
from inner_agent_definitions import adefault_inner_agent_node, default_inner_agent_node
from utils import shout_if_fails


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
    MAX_ROUND_DIGITS = 15

    def evaluate(self, expression: str) -> Union[int, float]:
        if not isinstance(expression, str) or not expression.strip():
            raise ValueError("Expression must be a non-empty string")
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
            if (
                not isinstance(node.func, ast.Name)
                or node.func.id not in self.FUNCTIONS
            ):
                raise ValueError("Unsupported function")
            if node.keywords:
                raise ValueError("Keyword arguments are not supported")
            arguments = [
                self._checked_number(self._eval_node(argument, depth + 1))
                for argument in node.args
            ]
            fname = node.func.id
            if fname == "abs" and len(arguments) != 1:
                raise ValueError("abs() takes exactly one argument")
            if fname == "pow":
                if len(arguments) not in (2, 3):
                    raise ValueError("pow() requires 2 or 3 arguments")
                if abs(float(arguments[1])) > self.MAX_EXPONENT:
                    raise ValueError(f"Exponent too large (max {self.MAX_EXPONENT})")
            if fname == "round":
                if len(arguments) not in (1, 2):
                    raise ValueError("round() requires 1 or 2 arguments")
                if len(arguments) == 2:
                    ndigits = arguments[1]
                    if not isinstance(ndigits, int) or abs(ndigits) > self.MAX_ROUND_DIGITS:
                        raise ValueError(
                            f"round() precision must be an integer within +/-{self.MAX_ROUND_DIGITS}"
                        )
            return self._checked_number(self.FUNCTIONS[fname](*arguments))
        raise ValueError(f"Unsupported expression: {type(node).__name__}")


_math_evaluator = SafeMathEvaluator()


@shout_if_fails
def load_superego_instructions() -> str:
    file_path = CONFIG["file_paths"]["superego_instructions"]
    with open(file_path, encoding="utf-8") as f:
        return f.read()


@tool
def superego_decision(allow: bool, message: str = "") -> str:
    """Make a decision on whether to allow or block the input."""
    text = (
        "✅ Superego allowed the prompt."
        if allow
        else "❌ Superego blocked the prompt."
    )
    if message:
        text += f"\n\n{message}"
    return text


@tool
def calculator(expression: str) -> str:
    """Safely evaluate a mathematical expression and return the result."""
    try:
        return str(_math_evaluator.evaluate(expression))
    except ValueError as exc:
        return f"Error: {exc}"


def should_continue_from_superego(
    state: MessagesState,
) -> Union[Literal["tools"], Literal["inner_agent"]]:
    last_message = state["messages"][-1]
    if isinstance(last_message, AIMessage) and getattr(
        last_message, "tool_calls", None
    ):
        return "tools"
    return "inner_agent"


def should_continue_from_tools(
    state: MessagesState,
) -> Union[Literal["inner_agent"], Literal[END]]:
    last_message = state["messages"][-1]
    if not isinstance(last_message, ToolMessage):
        return END
    if last_message.name == "superego_decision":
        allow_decision = "Superego allowed the prompt" in str(last_message.content)
        return "inner_agent" if allow_decision else END
    return "inner_agent"


def should_continue_from_inner_agent(
    state: MessagesState,
) -> Union[Literal["tools"], Literal[END]]:
    last_message = state["messages"][-1]
    if isinstance(last_message, AIMessage) and getattr(
        last_message, "tool_calls", None
    ):
        return "tools"
    return END


@shout_if_fails
def create_models():
    api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        raise ValueError("ANTHROPIC_API_KEY environment variable not set.")

    superego_model = ChatAnthropic(
        model=CONFIG["model_name"],
        streaming=CONFIG.get("streaming", True),
    ).bind_tools([superego_decision])

    inner_model = ChatAnthropic(
        model=CONFIG["model_name"],
        streaming=CONFIG.get("streaming", True),
    ).bind_tools([calculator])

    return superego_model, inner_model


def _build_superego_chain(config: dict, superego_model: Any):
    configurable = config.get("configurable", {}) if isinstance(config, dict) else {}
    constitution_content = configurable.get("constitution_content", "")
    adherence_levels_text = configurable.get("adherence_levels_text", "")
    superego_instructions = load_superego_instructions()

    system_prompt = f"{superego_instructions}"
    if constitution_content:
        system_prompt += f"\n\n{constitution_content}"
    else:
        system_prompt += (
            "\n\n## Constitution\nNo specific constitution provided for this run."
        )
    if adherence_levels_text:
        system_prompt += f"\n\n{adherence_levels_text}"

    prompt_template = ChatPromptTemplate.from_messages(
        [
            ("system", system_prompt),
            MessagesPlaceholder(variable_name="messages"),
        ]
    )
    return prompt_template | superego_model


def call_superego(
    state: MessagesState, config: dict, superego_model: Any
) -> Dict[str, List[BaseMessage]]:
    chain = _build_superego_chain(config, superego_model)
    response = chain.invoke({"messages": state["messages"]}, config)
    response.name = "superego"
    return {"messages": [response]}


async def acall_superego(
    state: MessagesState, config: dict, superego_model: Any
) -> Dict[str, List[BaseMessage]]:
    chain = _build_superego_chain(config, superego_model)
    response = await chain.ainvoke({"messages": state["messages"]}, config)
    response.name = "superego"
    return {"messages": [response]}


def run_inner_agent_only(
    state: MessagesState, inner_model: Any
) -> Dict[str, List[BaseMessage]]:
    return default_inner_agent_node(state, inner_model)


def _build_state_graphs(superego_model: Any, inner_model: Any):
    tool_node = ToolNode([superego_decision, calculator])

    async def superego_node(state: MessagesState, config: dict):
        return await acall_superego(state, config, superego_model)

    async def inner_node(state: MessagesState):
        return await adefault_inner_agent_node(state, inner_model)

    workflow = StateGraph(MessagesState)
    workflow.add_node("superego", superego_node)
    workflow.add_node("inner_agent", inner_node)
    workflow.add_node("tools", tool_node)
    workflow.add_edge(START, "superego")
    workflow.add_conditional_edges(
        "superego",
        should_continue_from_superego,
        {"tools": "tools", "inner_agent": "inner_agent"},
    )
    workflow.add_conditional_edges(
        "tools",
        should_continue_from_tools,
        {"inner_agent": "inner_agent", END: END},
    )
    workflow.add_conditional_edges(
        "inner_agent",
        should_continue_from_inner_agent,
        {"tools": "tools", END: END},
    )

    inner_workflow = StateGraph(MessagesState)
    inner_workflow.add_node("inner_agent", inner_node)
    inner_workflow.add_node("tools", tool_node)
    inner_workflow.add_edge(START, "inner_agent")
    inner_workflow.add_conditional_edges(
        "inner_agent",
        should_continue_from_inner_agent,
        {"tools": "tools", END: END},
    )
    inner_workflow.add_conditional_edges(
        "tools", lambda state: "inner_agent", {"inner_agent": "inner_agent"}
    )
    return workflow, inner_workflow


def build_studio_graph():
    """Factory referenced by langgraph.json for LangGraph Studio."""
    superego_model, inner_model = create_models()
    workflow, _ = _build_state_graphs(superego_model, inner_model)
    return workflow.compile(checkpointer=MemorySaver())


@shout_if_fails
async def create_workflow(
    superego_model: Any, inner_model: Any, db_path: str | None = None
) -> Tuple[
    Annotated[Any, "CompiledGraph"],
    AsyncSqliteSaver,
    Annotated[Any, "CompiledGraph"],
]:
    workflow, inner_workflow = _build_state_graphs(superego_model, inner_model)
    resolved_db_path = db_path or os.getenv(
        "SUPEREGO_CONVERSATIONS_DB_PATH",
        CONFIG.get("sessions_dir", "data/sessions") + "/conversations.db",
    )
    if resolved_db_path != ":memory:":
        db_dir = os.path.dirname(resolved_db_path)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)

    conn = await aiosqlite.connect(resolved_db_path)
    checkpointer = AsyncSqliteSaver(conn=conn)
    app = workflow.compile(checkpointer=checkpointer)
    inner_app = inner_workflow.compile(checkpointer=checkpointer)
    return app, checkpointer, inner_app
