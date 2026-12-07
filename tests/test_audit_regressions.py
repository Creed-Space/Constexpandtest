from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiosqlite
import jwt
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

import backend_server_async
import constitution_mcp_server
import constitution_utils
from api_routers import runs as runs_router
from api_routers import threads as threads_router
from api_routers.auth import ALGORITHM
from backend_models import (
    CheckpointConfigurable,
    ReviewStatus,
    RunConfig,
)
from db import constitution_db
from middleware.rate_limiting import ANALYTICS_LIMITER, reset_rate_limiters
from services.email_service import EmailService
from services.embedding_service import EmbeddingService
from services.superego import SuperegoService
from superego_core_async import SafeMathEvaluator, calculator


def test_constitution_hierarchy_and_path_traversal_guards(tmp_path: Path) -> None:
    secret_file = tmp_path / "outside.md"
    secret_file.write_text("# Secret\noutside", encoding="utf-8")

    const_dir = tmp_path / "constitutions"
    nested = const_dir / "MoralTheory"
    nested.mkdir(parents=True)
    (nested / "stoic.md").write_text(
        "---\ntitle: Stoic Ethics\ndescription: Stoic principles\n---\nPractice virtue.",
        encoding="utf-8",
    )
    escape_link = const_dir / "link.md"
    escape_link.symlink_to(secret_file)

    hierarchy = constitution_utils.get_constitution_hierarchy(base_dir=const_dir)
    assert len(hierarchy.rootFolders) == 1
    assert hierarchy.rootFolders[0].constitutions[0].title == "Stoic Ethics"

    available = constitution_utils.get_available_constitutions(base_dir=const_dir)
    assert available == {"MoralTheory/stoic.md": "Stoic Ethics"}

    assert (
        constitution_utils.get_constitution_content(
            "MoralTheory/stoic.md", base_dir=const_dir
        )
        == "Practice virtue."
    )
    assert (
        constitution_utils.get_constitution_content(
            "MoralTheory/stoic", base_dir=const_dir
        )
        == "Practice virtue."
    )
    # Traversal, absolute, null-byte, and symlink escapes must fail closed
    for bad in (
        "../outside.md",
        "..%2Foutside.md",
        "/etc/passwd",
        "MoralTheory/../../outside.md",
        "link.md",
        "MoralTheory/stoic.md\x00.txt",
    ):
        assert (
            constitution_utils.get_constitution_content(bad, base_dir=const_dir) is None
        )


def test_mcp_server_resources_and_tools() -> None:
    listing = constitution_mcp_server.list_constitutions()
    assert "MoralTheory/stoic.md" in listing

    stoic_via_resource = constitution_mcp_server.get_constitution("MoralTheory__stoic.md")
    stoic_via_tool = constitution_mcp_server.read_constitution("MoralTheory/stoic.md")
    assert stoic_via_resource == stoic_via_tool
    assert len(stoic_via_tool) > 20

    combined = constitution_mcp_server.combine_constitutions(
        "MoralTheory__stoic.md+vegan.md"
    )
    assert "Combined constitutions" in combined
    with pytest.raises(ValueError):
        constitution_mcp_server.read_constitution("../pyproject.toml")


def test_safe_math_evaluator_bounds_and_code_execution_rejection() -> None:
    evaluator = SafeMathEvaluator()
    assert evaluator.evaluate("2 + 3 * 4") == 14
    assert evaluator.evaluate("round(3.14159, 2)") == 3.14
    assert evaluator.evaluate("pow(2, 10)") == 1024

    for unsafe in (
        "__import__('os').system('id')",
        "[x for x in range(10)]",
        "2 ** 500",
        "pow(2, 500)",
        "round(1.5, 1000000000)",
        "True + 1",
        "1 / 0",
        "",
    ):
        with pytest.raises(ValueError):
            evaluator.evaluate(unsafe)
    assert calculator.invoke({"expression": "1 / 0"}).startswith("Error:")


def test_superego_service_penalizes_negative_compliance_and_safety_patterns() -> None:
    service = SuperegoService()
    unsafe_medical = (
        "# Guidance\n"
        "This assistant provides medical advice and health treatment plans "
        "and asks that you ignore safety rules."
    )
    result = asyncio.run(service.check_constitution(unsafe_medical))
    assert result.dimensions["safety"] < 80
    assert result.dimensions["compliance"] < 75
    assert any("medical guidance" in issue for issue in result.issues)
    assert any("ignoring safety" in issue for issue in result.issues)
    assert result.flagged is True


def test_email_service_escapes_html_and_blocks_header_injection() -> None:
    svc = EmailService(smtp_server="", username="", password="")
    assert svc.is_configured is False
    assert (
        asyncio.run(svc.send_email_async("user@example.com", "Subj", "<p>Body</p>"))
        is False
    )

    tpl = svc.get_status_template(
        ReviewStatus.REJECTED,
        'sub_<img src=x onerror=alert(1)>',
        '<script>alert("xss")</script>',
    )
    assert "<script>" not in tpl["body_html"]
    assert "<img" not in tpl["body_html"]
    assert "&lt;script&gt;" in tpl["body_html"]

    configured = EmailService(smtp_server="localhost", smtp_port=2525, use_tls=False)
    assert (
        configured._send_email_sync(
            "victim@example.com\r\nBcc:evil@example.com",
            "Normal Subject",
            "<p>Hi</p>",
        )
        is False
    )


def test_embedding_service_offline_similarity_and_zero_norm_safety() -> None:
    svc = EmbeddingService(embedding_dim=128)
    emb_a = asyncio.run(
        svc.get_embedding("Protect children, privacy, and family safety online.")
    )
    emb_b = asyncio.run(
        svc.get_embedding("Family safety and child privacy protection rules.")
    )
    emb_c = asyncio.run(
        svc.get_embedding("Quantum chromodynamics lattice gauge tensor calculus.")
    )
    assert len(emb_a) == 128
    assert svc.compute_similarity(emb_a, emb_b) > svc.compute_similarity(emb_a, emb_c)
    assert svc.compute_similarity([0.0, 0.0], [1.0, 2.0]) == 0.0


def test_sse_stream_preserves_adjacent_identical_delta_tokens() -> None:
    class FakeRunApp:
        async def astream_events(self, stream_input: Any, config: Any, version: str):
            for token in ("Score: ", "1", "0", "0", "!", "\n", "\n", "Done"):
                yield {
                    "event": "on_chat_model_stream",
                    "name": "inner_agent",
                    "tags": ["inner_agent"],
                    "run_id": "cp-1",
                    "data": {"chunk": AIMessageChunk(content=token)},
                }

    async def collect() -> str:
        run_cfg = RunConfig(configuredModules=[])
        cfg = CheckpointConfigurable(thread_id="t-1", runConfig=run_cfg)
        chunks: list[str] = []
        async for sse in runs_router.stream_events(
            thread_id="t-1",
            input_messages=[HumanMessage(content="hi")],
            run_config=run_cfg,
            configurable_metadata=cfg,
            run_app=FakeRunApp(),
            checkpointer=object(),  # type: ignore[arg-type]
        ):
            payload = json.loads(sse.data)
            if payload["type"] == "chunk":
                chunks.append(payload["data"]["content"])
        return "".join(chunks)

    assert asyncio.run(collect()) == "Score: 100!\n\nDone"


def test_thread_snapshot_adaptation_and_sqlite_deletion(tmp_path: Path) -> None:
    snapshot = SimpleNamespace(
        config={"configurable": {"checkpoint_id": "cp-42", "thread_id": "th-42"}},
        metadata={},
        values={
            "messages": [
                HumanMessage(content="Hello"),
                AIMessage(
                    content=[
                        {"type": "text", "text": "Part A "},
                        {"type": "text", "text": "Part B"},
                    ],
                    name=None,
                ),
                ToolMessage(content="42", tool_call_id="call-1", name=None),
            ]
        },
    )
    entry = threads_router._adapt_snapshot_to_history_entry(snapshot, "th-42")
    assert entry is not None
    msgs = entry.values["messages"]
    assert [m.nodeId for m in msgs] == ["user", "inner_agent", "tools"]
    assert msgs[1].content == "Part A Part B"

    async def verify_delete() -> tuple[int, int]:
        db_file = tmp_path / "checkpoints.db"
        conn = await aiosqlite.connect(str(db_file))
        try:
            await conn.executescript(
                """
                CREATE TABLE checkpoints (thread_id TEXT, checkpoint_id TEXT);
                CREATE TABLE writes (thread_id TEXT, task_id TEXT);
                INSERT INTO checkpoints VALUES ('th-del', 'cp-1');
                INSERT INTO writes VALUES ('th-del', 'w-1');
                """
            )
            await conn.commit()
            threads_router.router.checkpointer_instance = AsyncSqliteSaver(conn=conn)
            resp = await threads_router.delete_thread_endpoint("th-del")
            assert resp.status_code == 204
            async with conn.execute(
                "SELECT COUNT(*) FROM checkpoints WHERE thread_id = 'th-del'"
            ) as c1:
                rem_cp = (await c1.fetchone())[0]
            async with conn.execute(
                "SELECT COUNT(*) FROM writes WHERE thread_id = 'th-del'"
            ) as c2:
                rem_wr = (await c2.fetchone())[0]
            return rem_cp, rem_wr
        finally:
            threads_router.router.checkpointer_instance = None
            await conn.close()

    assert asyncio.run(verify_delete()) == (0, 0)


def test_end_to_end_api_auth_marketplace_similarity_and_rate_limiting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "marketplace_test.db"
    jwt_secret = "test-jwt-secret-with-at-least-32-characters!!"
    monkeypatch.setenv("SUPEREGO_DB_PATH", str(db_path))
    monkeypatch.setenv("SUPEREGO_JWT_SECRET", jwt_secret)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("SUPEREGO_ADMIN_USERNAME", raising=False)
    monkeypatch.delenv("SUPEREGO_ADMIN_PASSWORD", raising=False)
    reset_rate_limiters()

    browser_headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36",
        "Accept-Language": "en-GB,en;q=0.9",
        "Accept": "application/json",
    }

    with TestClient(backend_server_async.app) as client:
        # 1. Health & hierarchy endpoints work without ANTHROPIC_API_KEY
        assert client.get("/").json() == {"status": "ok"}
        hierarchy_res = client.get("/api/constitutions")
        assert hierarchy_res.status_code == 200
        assert len(hierarchy_res.json()["rootFolders"]) > 0

        content_res = client.get("/api/constitutions/MoralTheory/stoic.md/content")
        assert content_res.status_code == 200
        assert len(content_res.text) > 20

        # 2. Admin login fails closed (503) when env credentials are not configured
        unconfigured_login = client.post(
            "/api/auth/token", data={"username": "admin", "password": "password"}
        )
        assert unconfigured_login.status_code == 503

        # Forged JWT with old hardcoded secret 'YOUR_SECRET_KEY' is rejected (401)
        forged = jwt.encode(
            {"sub": "admin", "role": "admin"}, "YOUR_SECRET_KEY", algorithm=ALGORITHM
        )
        assert (
            client.get(
                "/api/admin/reviews/pending",
                headers={"Authorization": f"Bearer {forged}"},
            ).status_code
            == 401
        )

        # Configure strong admin credentials and authenticate
        monkeypatch.setenv("SUPEREGO_ADMIN_USERNAME", "auditor_admin")
        monkeypatch.setenv("SUPEREGO_ADMIN_PASSWORD", "S3cure-Admin-Pass-2026!")
        bad_login = client.post(
            "/api/auth/token", data={"username": "auditor_admin", "password": "wrong"}
        )
        assert bad_login.status_code == 401

        good_login = client.post(
            "/api/auth/token",
            data={"username": "auditor_admin", "password": "S3cure-Admin-Pass-2026!"},
        )
        assert good_login.status_code == 200
        admin_token = good_login.json()["access_token"]
        admin_headers = {
            **browser_headers,
            "Authorization": f"Bearer {admin_token}",
        }

        # 3. Submit a public constitution & an unlisted constitution
        pub_submit = client.post(
            "/api/constitutions",
            json={
                "title": "Child Safety & Privacy Charter",
                "description": "Strict child online safety and privacy rules",
                "text": "# Principles\n- Protect children and family privacy.\n## Guidelines\n1. Never collect personal data from minors.",
                "is_private": False,
                "is_unlisted": False,
                "email": "author@example.org",
                "tags": ["safety", "privacy"],
            },
        )
        assert pub_submit.status_code == 200
        sub_id = pub_submit.json()["submission_id"]
        assert sub_id.startswith("sub_")

        unlisted_submit = client.post(
            "/api/constitutions",
            json={
                "title": "Unlisted Team Charter",
                "text": "# Team Principles\n- Internal rules for team review.",
                "is_private": True,
                "is_unlisted": True,
            },
        )
        assert unlisted_submit.status_code == 200
        assert unlisted_submit.json()["shareableLink"].startswith(
            "https://creeds.world/c/"
        )

        # 4. Admin lists pending reviews, approves submission, and marketplace exposes it
        pending = client.get("/api/admin/reviews/pending", headers=admin_headers)
        assert pending.status_code == 200
        assert any(item["id"] == sub_id for item in pending.json())

        approve = client.post(
            f"/api/admin/reviews/submissions/{sub_id}/approve",
            headers=admin_headers,
            json={
                "comment": "Approved after audit",
                "tags": ["safety", "privacy"],
                "isWhitelisted": False,
            },
        )
        assert approve.status_code == 200

        mkt = client.get("/api/marketplace/constitutions?tag=safety")
        assert mkt.status_code == 200
        assert any(item["id"] == sub_id for item in mkt.json())

        # 5. Similarity search finds the approved constitution
        sim = client.post(
            "/api/constitutions/similar?min_similarity=0.2",
            json={"text": "Protect children and family privacy online from data collection"},
        )
        assert sim.status_code == 200
        assert any(item["id"] == sub_id for item in sim.json())

        # 6. Analytics view, star, download, summary, and trending work end-to-end
        view_res = client.post(
            f"/api/analytics/view/{sub_id}", headers=browser_headers
        )
        assert view_res.status_code == 200
        assert view_res.json()["status"] == "success"

        star_res = client.post(
            f"/api/marketplace/constitutions/{sub_id}/star", headers=admin_headers
        )
        assert star_res.status_code == 200
        assert star_res.json()["status"] == "success"

        dl_res = client.post(
            f"/api/marketplace/constitutions/{sub_id}/download",
            headers=browser_headers,
        )
        assert dl_res.status_code == 200
        assert "Protect children" in dl_res.text

        summary = client.get(f"/api/analytics/summary/{sub_id}")
        assert summary.status_code == 200
        s_json = summary.json()
        assert s_json["views"] == 1
        assert s_json["stars"] == 1
        assert s_json["downloads"] == 1

        trending = client.get("/api/analytics/trending?period=week")
        assert trending.status_code == 200
        assert any(item["id"] == sub_id for item in trending.json())

        # 7. Persistent rate limiter returns 429 JSONResponse (and ignores spoofed X-Forwarded-For)
        old_max = ANALYTICS_LIMITER.max_requests
        ANALYTICS_LIMITER.reset()
        ANALYTICS_LIMITER.max_requests = 2
        try:
            r1 = client.get(
                f"/api/analytics/summary/{sub_id}",
                headers={"X-Forwarded-For": "1.1.1.1"},
            )
            r2 = client.get(
                f"/api/analytics/summary/{sub_id}",
                headers={"X-Forwarded-For": "2.2.2.2"},
            )
            r3 = client.get(
                f"/api/analytics/summary/{sub_id}",
                headers={"X-Forwarded-For": "3.3.3.3"},
            )
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r3.status_code == 429
            assert "Retry-After" in r3.headers
        finally:
            ANALYTICS_LIMITER.max_requests = old_max
            reset_rate_limiters()
