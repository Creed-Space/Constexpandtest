from typing import Any, Dict, List

from langchain_core.messages import BaseMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langgraph.graph import MessagesState

from config import CONFIG
from utils import shout_if_fails


@shout_if_fails
def load_inner_agent_instructions() -> str:
    file_path = CONFIG["file_paths"]["inner_agent_instructions"]
    with open(file_path, encoding="utf-8") as f:
        return f.read()


def create_default_inner_agent_runnable(inner_model: Any):
    """Create the default runnable chain for the inner agent."""
    inner_agent_instructions = load_inner_agent_instructions()
    prompt_template = ChatPromptTemplate.from_messages(
        [
            ("system", inner_agent_instructions),
            MessagesPlaceholder(variable_name="messages"),
        ]
    )
    return prompt_template | inner_model


def default_inner_agent_node(
    state: MessagesState, inner_model: Any
) -> Dict[str, List[BaseMessage]]:
    """Execute the default inner agent logic synchronously."""
    chain = create_default_inner_agent_runnable(inner_model)
    response = chain.invoke({"messages": state["messages"]})
    response.name = "inner_agent"
    return {"messages": [response]}


async def adefault_inner_agent_node(
    state: MessagesState, inner_model: Any
) -> Dict[str, List[BaseMessage]]:
    """Execute the default inner agent logic asynchronously without blocking the event loop."""
    chain = create_default_inner_agent_runnable(inner_model)
    response = await chain.ainvoke({"messages": state["messages"]})
    response.name = "inner_agent"
    return {"messages": [response]}
