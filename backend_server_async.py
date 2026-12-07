# backend_server_async.py
import logging
import os
import traceback
from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from api_routers import analytics as analytics_router
from api_routers import auth as auth_router
from api_routers import constitutions as constitutions_router
from api_routers import runs as runs_router
from api_routers import threads as threads_router
from db.constitution_db import close_db_pool, init_db_pool
from middleware.rate_limiting import rate_limiting_middleware
from superego_core_async import create_models, create_workflow

graph_app: Any = None
checkpointer: Optional[BaseCheckpointSaver] = None
inner_agent_app: Any = None


def get_allowed_cors_origins() -> list[str]:
    """Return explicit browser origins allowed to call the API."""
    configured = os.getenv(
        "SUPEREGO_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    )
    origins = [origin.strip() for origin in configured.split(",") if origin.strip()]
    if not origins or "*" in origins:
        raise RuntimeError(
            "SUPEREGO_CORS_ORIGINS must contain explicit origins and cannot use '*'"
        )
    return origins


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize marketplace DB and LangGraph workflow (degrading gracefully if API key absent)."""
    global graph_app, checkpointer, inner_agent_app
    await init_db_pool()
    if os.getenv("ANTHROPIC_API_KEY", "").strip():
        try:
            superego_model, inner_model = create_models()
            graph_app, checkpointer, inner_agent_app = await create_workflow(
                superego_model=superego_model, inner_model=inner_model
            )
            runs_router.router.graph_app_instance = graph_app
            runs_router.router.checkpointer_instance = checkpointer
            threads_router.router.graph_app_instance = graph_app
            threads_router.router.checkpointer_instance = checkpointer
        except Exception as exc:
            logging.error("Error initializing LangGraph models: %s", exc)
            traceback.print_exc()
            raise RuntimeError("Failed to initialize backend components") from exc
    else:
        logging.warning(
            "ANTHROPIC_API_KEY is not set; starting in non-LLM mode (constitutions, auth, and marketplace routes active)."
        )

    yield

    if (
        checkpointer
        and isinstance(checkpointer, AsyncSqliteSaver)
        and checkpointer.conn
    ):
        try:
            await checkpointer.conn.close()
        except Exception as exc:
            logging.warning("Error closing checkpointer connection: %s", exc)
    await close_db_pool()


app = FastAPI(title="Superego Backend", lifespan=lifespan)


@app.get("/")
def healthcheck():
    return {"status": "ok"}


@app.get("/health")
def health():
    return {"status": "ok", "llm_ready": runs_router.router.graph_app_instance is not None}


app.middleware("http")(rate_limiting_middleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_allowed_cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Session-ID"],
)

app.include_router(auth_router.router)
app.include_router(runs_router.router)
app.include_router(threads_router.router)
app.include_router(constitutions_router.router)
app.include_router(analytics_router.router)


if __name__ == "__main__":
    import uvicorn

    host = os.getenv("BACKEND_HOST", "127.0.0.1")
    port = int(os.getenv("BACKEND_PORT", "8000"))
    reload = os.getenv("BACKEND_RELOAD", "false").lower() == "true"
    uvicorn.run(
        "backend_server_async:app",
        host=host,
        port=port,
        reload=reload,
        log_level="info",
    )
