import json
import logging
import math
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import aiosqlite

from backend_models import ReviewStatus, ReviewSubmission, SuperegoCheck
from config import CONFIG
from services.embedding_service import EmbeddingService

_conn: Optional[aiosqlite.Connection] = None


def _default_db_path() -> str:
    configured = os.getenv("SUPEREGO_DB_PATH")
    if configured:
        return configured
    sessions_dir = Path(CONFIG.get("sessions_dir", "data/sessions"))
    sessions_dir.mkdir(parents=True, exist_ok=True)
    return str(sessions_dir / "marketplace.db")


async def get_db() -> aiosqlite.Connection:
    global _conn
    if _conn is None:
        await init_db_pool()
    assert _conn is not None
    return _conn


async def init_db_pool(dsn: Optional[str] = None) -> aiosqlite.Connection:
    """Initialize the SQLite database connection and schema idempotently."""
    global _conn
    if _conn is not None:
        await _conn.close()
        _conn = None

    db_target = dsn or _default_db_path()
    if db_target.startswith("sqlite:///"):
        db_target = db_target.removeprefix("sqlite:///")
    if db_target != ":memory:":
        Path(db_target).parent.mkdir(parents=True, exist_ok=True)

    conn = await aiosqlite.connect(db_target)
    conn.row_factory = aiosqlite.Row
    await conn.execute("PRAGMA foreign_keys = ON")

    await conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS constitutions (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            description TEXT,
            text TEXT NOT NULL,
            author_id TEXT,
            author_email TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            is_private INTEGER NOT NULL DEFAULT 1,
            is_unlisted INTEGER NOT NULL DEFAULT 0,
            is_whitelisted INTEGER NOT NULL DEFAULT 0,
            reviewer_id TEXT,
            reviewer_comments TEXT,
            superego_result TEXT,
            mcp_status TEXT DEFAULT NULL,
            mcp_registered_at TEXT DEFAULT NULL,
            mcp_last_updated_at TEXT DEFAULT NULL
        );

        CREATE TABLE IF NOT EXISTS constitution_tags (
            constitution_id TEXT NOT NULL REFERENCES constitutions(id) ON DELETE CASCADE,
            tag TEXT NOT NULL,
            PRIMARY KEY (constitution_id, tag)
        );

        CREATE TABLE IF NOT EXISTS constitution_analytics (
            constitution_id TEXT PRIMARY KEY REFERENCES constitutions(id) ON DELETE CASCADE,
            views INTEGER NOT NULL DEFAULT 0,
            downloads INTEGER NOT NULL DEFAULT 0,
            uses INTEGER NOT NULL DEFAULT 0,
            stars INTEGER NOT NULL DEFAULT 0,
            average_rating REAL
        );

        CREATE TABLE IF NOT EXISTS constitution_share_links (
            share_code TEXT PRIMARY KEY,
            constitution_id TEXT NOT NULL REFERENCES constitutions(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS constitution_embeddings (
            constitution_id TEXT PRIMARY KEY REFERENCES constitutions(id) ON DELETE CASCADE,
            embedding_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS constitution_views (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            constitution_id TEXT NOT NULL REFERENCES constitutions(id) ON DELETE CASCADE,
            user_id TEXT,
            ip_hash TEXT,
            viewed_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS constitution_downloads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            constitution_id TEXT NOT NULL REFERENCES constitutions(id) ON DELETE CASCADE,
            user_id TEXT,
            downloaded_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS constitution_stars (
            constitution_id TEXT NOT NULL REFERENCES constitutions(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL,
            starred_at TEXT NOT NULL,
            PRIMARY KEY (constitution_id, user_id)
        );

        CREATE TABLE IF NOT EXISTS constitution_uses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            constitution_id TEXT NOT NULL REFERENCES constitutions(id) ON DELETE CASCADE,
            mcp_server_id TEXT,
            used_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS constitution_views_date_idx ON constitution_views (viewed_at);
        CREATE INDEX IF NOT EXISTS constitution_stars_user_idx ON constitution_stars (user_id);
        """
    )
    await conn.commit()
    _conn = conn
    return conn


async def close_db_pool() -> None:
    global _conn
    if _conn is not None:
        await _conn.close()
        _conn = None


def _row_to_review_submission(
    row: aiosqlite.Row, tags: List[str]
) -> ReviewSubmission:
    superego_result = None
    if row["superego_result"]:
        superego_result = SuperegoCheck.model_validate(
            json.loads(row["superego_result"])
        )
    return ReviewSubmission(
        id=row["id"],
        text=row["text"],
        title=row["title"],
        description=row["description"],
        email=row["author_email"],
        superego_result=superego_result,
        status=ReviewStatus(row["status"]),
        is_private=bool(row["is_private"]),
        is_unlisted=bool(row["is_unlisted"]),
        reviewer_id=row["reviewer_id"],
        reviewer_comments=row["reviewer_comments"],
        submitted_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
        tags=tags,
        is_whitelisted=bool(row["is_whitelisted"]),
    )


async def _fetch_tags(conn: aiosqlite.Connection, constitution_id: str) -> List[str]:
    async with conn.execute(
        "SELECT tag FROM constitution_tags WHERE constitution_id = ? ORDER BY tag ASC",
        (constitution_id,),
    ) as cursor:
        rows = await cursor.fetchall()
    return [row["tag"] for row in rows]


async def store_submission(submission: ReviewSubmission) -> None:
    conn = await get_db()
    now_iso = submission.submitted_at.astimezone(UTC).isoformat()
    updated_iso = submission.updated_at.astimezone(UTC).isoformat()
    title = (submission.title or "Untitled Constitution").strip()
    superego_json = (
        json.dumps(submission.superego_result.model_dump())
        if submission.superego_result is not None
        else None
    )
    unique_tags = sorted({tag.strip() for tag in (submission.tags or []) if tag and tag.strip()})

    await conn.execute(
        """
        INSERT INTO constitutions (
            id, title, description, text, author_email, created_at, updated_at,
            status, is_private, is_unlisted, is_whitelisted, reviewer_id,
            reviewer_comments, superego_result
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            submission.id,
            title,
            submission.description,
            submission.text,
            submission.email,
            now_iso,
            updated_iso,
            submission.status.value,
            int(submission.is_private),
            int(submission.is_unlisted),
            int(submission.is_whitelisted),
            submission.reviewer_id,
            submission.reviewer_comments,
            superego_json,
        ),
    )
    if unique_tags:
        await conn.executemany(
            "INSERT OR IGNORE INTO constitution_tags (constitution_id, tag) VALUES (?, ?)",
            [(submission.id, tag) for tag in unique_tags],
        )
    await conn.execute(
        "INSERT OR IGNORE INTO constitution_analytics (constitution_id) VALUES (?)",
        (submission.id,),
    )
    await conn.commit()


async def update_submission(submission: ReviewSubmission) -> None:
    conn = await get_db()
    now_iso = datetime.now(UTC).isoformat()
    title = (submission.title or "Untitled Constitution").strip()
    superego_json = (
        json.dumps(submission.superego_result.model_dump())
        if submission.superego_result is not None
        else None
    )
    unique_tags = sorted({tag.strip() for tag in (submission.tags or []) if tag and tag.strip()})
    # Approved marketplace items become public unless explicitly kept private/unlisted
    is_private = (
        False
        if submission.status == ReviewStatus.APPROVED and not submission.is_unlisted
        else submission.is_private
    )

    await conn.execute(
        """
        UPDATE constitutions SET
            title = ?,
            description = ?,
            status = ?,
            is_private = ?,
            updated_at = ?,
            reviewer_id = ?,
            reviewer_comments = ?,
            is_whitelisted = ?,
            superego_result = ?
        WHERE id = ?
        """,
        (
            title,
            submission.description,
            submission.status.value,
            int(is_private),
            now_iso,
            submission.reviewer_id,
            submission.reviewer_comments,
            int(submission.is_whitelisted),
            superego_json,
            submission.id,
        ),
    )
    await conn.execute(
        "DELETE FROM constitution_tags WHERE constitution_id = ?", (submission.id,)
    )
    if unique_tags:
        await conn.executemany(
            "INSERT OR IGNORE INTO constitution_tags (constitution_id, tag) VALUES (?, ?)",
            [(submission.id, tag) for tag in unique_tags],
        )
    await conn.commit()


async def get_submission_by_id(submission_id: str) -> Optional[ReviewSubmission]:
    conn = await get_db()
    async with conn.execute(
        "SELECT * FROM constitutions WHERE id = ?", (submission_id,)
    ) as cursor:
        row = await cursor.fetchone()
    if row is None:
        return None
    tags = await _fetch_tags(conn, submission_id)
    return _row_to_review_submission(row, tags)


async def get_constitution_by_id(constitution_id: str) -> Optional[Dict[str, Any]]:
    submission = await get_submission_by_id(constitution_id)
    if submission is None:
        return None
    return submission.model_dump()


async def get_all_pending_reviews() -> List[ReviewSubmission]:
    conn = await get_db()
    async with conn.execute(
        """
        SELECT * FROM constitutions
        WHERE status IN ('pending', 'under_review')
        ORDER BY created_at DESC
        """
    ) as cursor:
        rows = await cursor.fetchall()
    results: List[ReviewSubmission] = []
    for row in rows:
        tags = await _fetch_tags(conn, row["id"])
        results.append(_row_to_review_submission(row, tags))
    return results


async def get_marketplace_constitutions(
    tags_filter: Optional[List[str]] = None,
    search: Optional[str] = None,
    sort: str = "popular",
) -> List[Dict[str, Any]]:
    conn = await get_db()
    async with conn.execute(
        """
        SELECT c.*, a.views, a.downloads, a.uses, a.stars, a.average_rating
        FROM constitutions c
        LEFT JOIN constitution_analytics a ON c.id = a.constitution_id
        WHERE c.is_private = 0 AND c.is_unlisted = 0 AND c.status = 'approved'
        """
    ) as cursor:
        rows = await cursor.fetchall()

    items: List[Dict[str, Any]] = []
    search_q = search.strip().lower() if search else ""
    wanted_tags = {t.strip().lower() for t in (tags_filter or []) if t.strip()}

    for row in rows:
        row_tags = await _fetch_tags(conn, row["id"])
        lower_tags = {t.lower() for t in row_tags}
        if wanted_tags and not wanted_tags.issubset(lower_tags):
            continue
        if search_q:
            haystack = f"{row['title']} {row['description'] or ''}".lower()
            if search_q not in haystack and not any(search_q in t for t in lower_tags):
                continue
        items.append(
            {
                "id": row["id"],
                "title": row["title"],
                "description": row["description"],
                "author": row["author_id"] or "Anonymous",
                "tags": row_tags,
                "createdAt": row["created_at"],
                "analytics": {
                    "views": row["views"] or 0,
                    "downloads": row["downloads"] or 0,
                    "uses": row["uses"] or 0,
                    "forks": 0,
                    "stars": row["stars"] or 0,
                    "averageRating": row["average_rating"],
                },
            }
        )

    if sort == "recent":
        items.sort(key=lambda x: x["createdAt"], reverse=True)
    elif sort == "alphabetical":
        items.sort(key=lambda x: x["title"].lower())
    else:
        items.sort(key=lambda x: x["analytics"]["stars"], reverse=True)
    return items


async def store_shareable_link(submission_id: str, share_code: str) -> None:
    conn = await get_db()
    await conn.execute(
        """
        INSERT OR REPLACE INTO constitution_share_links (share_code, constitution_id, created_at)
        VALUES (?, ?, ?)
        """,
        (share_code, submission_id, datetime.now(UTC).isoformat()),
    )
    await conn.commit()


async def get_submission_by_share_code(share_code: str) -> Optional[ReviewSubmission]:
    conn = await get_db()
    async with conn.execute(
        "SELECT constitution_id FROM constitution_share_links WHERE share_code = ?",
        (share_code,),
    ) as cursor:
        row = await cursor.fetchone()
    if row is None:
        return None
    return await get_submission_by_id(row["constitution_id"])


async def update_mcp_status(submission_id: str, status: str) -> None:
    conn = await get_db()
    now_iso = datetime.now(UTC).isoformat()
    await conn.execute(
        """
        UPDATE constitutions
        SET mcp_status = ?,
            mcp_last_updated_at = ?,
            mcp_registered_at = COALESCE(mcp_registered_at, ?)
        WHERE id = ?
        """,
        (status, now_iso, now_iso, submission_id),
    )
    await conn.commit()


async def get_all_whitelisted_constitutions() -> List[ReviewSubmission]:
    conn = await get_db()
    async with conn.execute(
        "SELECT * FROM constitutions WHERE is_whitelisted = 1"
    ) as cursor:
        rows = await cursor.fetchall()
    return [
        _row_to_review_submission(row, await _fetch_tags(conn, row["id"]))
        for row in rows
    ]


async def update_constitution_analytics(
    constitution_id: str, uses: Optional[int] = None
) -> None:
    conn = await get_db()
    if uses is not None:
        await conn.execute(
            "UPDATE constitution_analytics SET uses = ? WHERE constitution_id = ?",
            (int(uses), constitution_id),
        )
        await conn.commit()


async def store_constitution_embedding(
    constitution_id: str, embedding: List[float]
) -> None:
    conn = await get_db()
    await conn.execute(
        """
        INSERT OR REPLACE INTO constitution_embeddings (constitution_id, embedding_json, updated_at)
        VALUES (?, ?, ?)
        """,
        (constitution_id, json.dumps(embedding), datetime.now(UTC).isoformat()),
    )
    await conn.commit()


async def get_constitution_embedding(constitution_id: str) -> Optional[List[float]]:
    conn = await get_db()
    async with conn.execute(
        "SELECT embedding_json FROM constitution_embeddings WHERE constitution_id = ?",
        (constitution_id,),
    ) as cursor:
        row = await cursor.fetchone()
    if row is None:
        return None
    return [float(x) for x in json.loads(row["embedding_json"])]


def _cosine_similarity(vec1: List[float], vec2: List[float]) -> float:
    if not vec1 or not vec2:
        return 0.0
    n = min(len(vec1), len(vec2))
    dot = sum(vec1[i] * vec2[i] for i in range(n))
    norm1 = math.sqrt(sum(vec1[i] * vec1[i] for i in range(n)))
    norm2 = math.sqrt(sum(vec2[i] * vec2[i] for i in range(n)))
    if norm1 == 0.0 or norm2 == 0.0:
        return 0.0
    return float(max(0.0, min(1.0, dot / (norm1 * norm2))))


async def find_similar_constitutions(
    embedding: List[float], limit: int = 10, min_similarity: float = 0.5
) -> List[Dict[str, Any]]:
    conn = await get_db()
    async with conn.execute(
        """
        SELECT c.id, c.title, c.description, c.author_id, c.author_email, c.created_at, e.embedding_json
        FROM constitution_embeddings e
        JOIN constitutions c ON e.constitution_id = c.id
        WHERE c.is_private = 0 AND c.is_unlisted = 0 AND c.status = 'approved'
        """
    ) as cursor:
        rows = await cursor.fetchall()

    scored: List[Dict[str, Any]] = []
    for row in rows:
        candidate_vec = [float(x) for x in json.loads(row["embedding_json"])]
        sim = _cosine_similarity(embedding, candidate_vec)
        if sim >= min_similarity:
            tags = await _fetch_tags(conn, row["id"])
            scored.append(
                {
                    "id": row["id"],
                    "title": row["title"],
                    "description": row["description"],
                    "author_id": row["author_id"],
                    "author_email": row["author_email"],
                    "created_at": row["created_at"],
                    "tags": tags,
                    "similarity": sim,
                }
            )
    scored.sort(key=lambda item: item["similarity"], reverse=True)
    return scored[:limit]


async def get_tag_counts() -> List[Dict[str, Any]]:
    conn = await get_db()
    async with conn.execute(
        """
        SELECT t.tag, COUNT(*) AS count
        FROM constitution_tags t
        JOIN constitutions c ON c.id = t.constitution_id
        WHERE c.is_private = 0 AND c.is_unlisted = 0 AND c.status = 'approved'
        GROUP BY t.tag
        ORDER BY count DESC, t.tag ASC
        """
    ) as cursor:
        rows = await cursor.fetchall()
    if rows:
        return [{"tag": row["tag"], "count": row["count"]} for row in rows]
    return [
        {"tag": "safety", "count": 0},
        {"tag": "ethics", "count": 0},
        {"tag": "governance", "count": 0},
        {"tag": "guidelines", "count": 0},
    ]


async def generate_embeddings_for_new_constitutions() -> None:
    conn = await get_db()
    async with conn.execute(
        """
        SELECT c.id, c.text
        FROM constitutions c
        LEFT JOIN constitution_embeddings e ON c.id = e.constitution_id
        WHERE e.constitution_id IS NULL AND c.status = 'approved'
        LIMIT 50
        """
    ) as cursor:
        rows = await cursor.fetchall()
    if not rows:
        return
    service = EmbeddingService()
    for row in rows:
        try:
            emb = await service.get_embedding(row["text"])
            await store_constitution_embedding(row["id"], emb)
        except Exception as exc:
            logging.error("Error generating embedding for %s: %s", row["id"], exc)
