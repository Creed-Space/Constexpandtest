# api_routers/threads.py
import traceback
from typing import Any, List, Optional

import aiosqlite
from fastapi import APIRouter, HTTPException, Path as FastApiPath, Response, status
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
try:
    from langgraph.types import StateSnapshot
except ImportError:
    from langgraph.pregel import StateSnapshot  # type: ignore[no-redef]

from backend_models import (
    AiApiMessageModel,
    HistoryEntry,
    HumanApiMessageModel,
    MessageTypeModel,
    RunConfig,
    SystemApiMessageModel,
    ToolApiMessageModel,
)

router = APIRouter(prefix="/api/threads", tags=["threads"])
router.checkpointer_instance = None
router.graph_app_instance = None


def _adapt_snapshot_to_history_entry(
    state_snapshot: StateSnapshot, default_thread_id: str
) -> Optional[HistoryEntry]:
    """Convert a LangGraph StateSnapshot into a frontend-compatible HistoryEntry."""
    if not state_snapshot or not state_snapshot.values or not state_snapshot.config:
        return None

    config = state_snapshot.config
    values = state_snapshot.values
    checkpoint_id = config.get("configurable", {}).get("checkpoint_id")
    if not checkpoint_id:
        raise ValueError(
            "checkpoint_id missing in state_snapshot.config['configurable']"
        )

    thread_id = config.get("configurable", {}).get("thread_id", default_thread_id)
    run_config_dict = config.get("configurable", {}).get("runConfig")
    try:
        run_config_obj = (
            RunConfig.model_validate(run_config_dict)
            if run_config_dict
            else RunConfig(configuredModules=[])
        )
    except Exception:
        run_config_obj = RunConfig(configuredModules=[])

    raw_messages = values.get("messages", [])
    if not isinstance(raw_messages, list):
        raw_messages = []

    adapted_messages: List[MessageTypeModel] = []
    for i, msg in enumerate(raw_messages):
        msg_name = getattr(msg, "name", None)
        msg_type = getattr(msg, "type", None)
        additional_kwargs = getattr(msg, "additional_kwargs", None)

        if msg_type == "human":
            adapted_messages.append(
                HumanApiMessageModel.model_validate(
                    {
                        "type": "human",
                        "content": str(msg.content),
                        "name": msg_name,
                        "tool_call_id": None,
                        "additional_kwargs": additional_kwargs,
                        "nodeId": "user",
                    }
                )
            )
        elif msg_type == "ai":
            raw_content = msg.content
            if isinstance(raw_content, list):
                text_parts = [
                    str(part.get("text", ""))
                    for part in raw_content
                    if isinstance(part, dict) and part.get("type") == "text"
                ]
                extracted_content: Optional[str] = "".join(text_parts)
            elif isinstance(raw_content, str):
                extracted_content = raw_content
            elif raw_content is None:
                extracted_content = None
            else:
                extracted_content = str(raw_content)

            tool_calls = getattr(msg, "tool_calls", [])
            if not isinstance(tool_calls, list):
                tool_calls = []
            invalid_tool_calls = getattr(msg, "invalid_tool_calls", [])
            if not isinstance(invalid_tool_calls, list):
                invalid_tool_calls = []

            adapted_messages.append(
                AiApiMessageModel.model_validate(
                    {
                        "type": "ai",
                        "content": extracted_content,
                        "name": msg_name,
                        "tool_call_id": None,
                        "additional_kwargs": additional_kwargs,
                        "tool_calls": tool_calls,
                        "invalid_tool_calls": invalid_tool_calls,
                        "nodeId": msg_name or "inner_agent",
                    }
                )
            )
        elif msg_type == "tool":
            adapted_messages.append(
                ToolApiMessageModel.model_validate(
                    {
                        "type": "tool",
                        "content": str(msg.content),
                        "name": msg_name,
                        "tool_call_id": str(
                            getattr(msg, "tool_call_id", None) or f"missing_id_{i}"
                        ),
                        "additional_kwargs": additional_kwargs,
                        "is_error": isinstance(msg.content, Exception)
                        or getattr(msg, "status", None) == "error",
                        "nodeId": msg_name or "tools",
                    }
                )
            )
        elif msg_type == "system":
            adapted_messages.append(
                SystemApiMessageModel.model_validate(
                    {
                        "type": "system",
                        "content": str(msg.content),
                        "name": msg_name,
                        "tool_call_id": None,
                        "additional_kwargs": additional_kwargs,
                        "nodeId": msg_name or "system",
                    }
                )
            )

    return HistoryEntry(
        checkpoint_id=str(checkpoint_id),
        thread_id=str(thread_id),
        values={"messages": adapted_messages},
        runConfig=run_config_obj,
    )


@router.get("/{thread_id}/latest", response_model=HistoryEntry)
async def get_thread_latest_endpoint(
    thread_id: str = FastApiPath(..., title="The checkpoint thread ID (UUID string)"),
):
    graph_app = router.graph_app_instance
    if not graph_app:
        raise HTTPException(
            status_code=503, detail="Graph application service unavailable."
        )

    try:
        config = {"configurable": {"thread_id": thread_id}}
        state_snapshot: Optional[StateSnapshot] = await graph_app.aget_state(config)

        if not state_snapshot or not state_snapshot.config.get("configurable", {}).get(
            "checkpoint_id"
        ):
            checkpointer = router.checkpointer_instance
            if checkpointer:
                cp_tuple = await checkpointer.aget_tuple(config)
                if not cp_tuple:
                    raise HTTPException(
                        status_code=404,
                        detail=f"No history found for thread ID: {thread_id}",
                    )
            if not state_snapshot:
                raise HTTPException(
                    status_code=404,
                    detail=f"Could not retrieve latest state for thread ID: {thread_id}",
                )

        history_entry = _adapt_snapshot_to_history_entry(state_snapshot, thread_id)
        if not history_entry:
            run_config_dict = state_snapshot.config.get("configurable", {}).get(
                "runConfig"
            )
            try:
                run_config_obj = (
                    RunConfig.model_validate(run_config_dict)
                    if run_config_dict
                    else RunConfig(configuredModules=[])
                )
            except Exception:
                run_config_obj = RunConfig(configuredModules=[])
            return HistoryEntry(
                checkpoint_id="empty-state",
                thread_id=thread_id,
                values={"messages": []},
                runConfig=run_config_obj,
            )
        return history_entry
    except HTTPException:
        raise
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(
            status_code=500, detail=f"Failed to load latest history: {exc}"
        ) from exc


@router.get("/{thread_id}/history", response_model=List[HistoryEntry])
async def get_thread_history_endpoint(
    thread_id: str = FastApiPath(..., title="The checkpoint thread ID (UUID string)"),
):
    graph_app = router.graph_app_instance
    if not graph_app:
        raise HTTPException(
            status_code=503, detail="Graph application service unavailable."
        )

    history_entries: List[HistoryEntry] = []
    try:
        config = {"configurable": {"thread_id": thread_id}}
        async for state_snapshot in graph_app.aget_state_history(config):
            entry = _adapt_snapshot_to_history_entry(state_snapshot, thread_id)
            if entry:
                history_entries.append(entry)
        return history_entries
    except HTTPException:
        raise
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(
            status_code=500, detail=f"Failed to load history: {exc}"
        ) from exc


@router.delete("/{thread_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_thread_endpoint(
    thread_id: str = FastApiPath(..., title="The LangGraph thread ID to delete"),
):
    checkpointer = router.checkpointer_instance
    if not checkpointer:
        raise HTTPException(status_code=503, detail="Checkpointer service unavailable.")
    if not isinstance(checkpointer, AsyncSqliteSaver):
        raise HTTPException(
            status_code=501,
            detail="Deletion not supported for this checkpointer type.",
        )

    try:
        async with checkpointer.conn.cursor() as cursor:
            await cursor.execute(
                "DELETE FROM checkpoints WHERE thread_id = ?", (thread_id,)
            )
            await cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='writes'"
            )
            if await cursor.fetchone() is not None:
                await cursor.execute(
                    "DELETE FROM writes WHERE thread_id = ?", (thread_id,)
                )
        await checkpointer.conn.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except aiosqlite.Error as db_err:
        traceback.print_exc()
        raise HTTPException(
            status_code=500, detail=f"Database error deleting thread: {db_err}"
        ) from db_err
