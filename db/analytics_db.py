# db/analytics_db.py
import logging
from datetime import UTC, date, datetime, timedelta
from typing import Any, Dict, List, Optional

from db.constitution_db import get_db


async def record_view(
    constitution_id: str,
    user_id: Optional[str] = None,
    ip_hash: Optional[str] = None,
) -> bool:
    conn = await get_db()
    async with conn.execute(
        "SELECT 1 FROM constitutions WHERE id = ?", (constitution_id,)
    ) as cur:
        if await cur.fetchone() is None:
            return False

    now_iso = datetime.now(UTC).isoformat()
    month_ago_iso = (datetime.now(UTC) - timedelta(days=30)).isoformat()
    await conn.execute(
        "INSERT OR IGNORE INTO constitution_analytics (constitution_id) VALUES (?)",
        (constitution_id,),
    )
    await conn.execute(
        "UPDATE constitution_analytics SET views = views + 1 WHERE constitution_id = ?",
        (constitution_id,),
    )
    await conn.execute(
        """
        INSERT INTO constitution_views (constitution_id, user_id, ip_hash, viewed_at)
        VALUES (?, ?, ?, ?)
        """,
        (constitution_id, user_id, ip_hash, now_iso),
    )
    await conn.execute(
        "DELETE FROM constitution_views WHERE viewed_at < ? AND ip_hash IS NOT NULL",
        (month_ago_iso,),
    )
    await conn.commit()
    return True


async def record_download(
    constitution_id: str, user_id: Optional[str] = None
) -> bool:
    conn = await get_db()
    async with conn.execute(
        "SELECT 1 FROM constitutions WHERE id = ?", (constitution_id,)
    ) as cur:
        if await cur.fetchone() is None:
            return False

    await conn.execute(
        "INSERT OR IGNORE INTO constitution_analytics (constitution_id) VALUES (?)",
        (constitution_id,),
    )
    await conn.execute(
        "UPDATE constitution_analytics SET downloads = downloads + 1 WHERE constitution_id = ?",
        (constitution_id,),
    )
    await conn.execute(
        """
        INSERT INTO constitution_downloads (constitution_id, user_id, downloaded_at)
        VALUES (?, ?, ?)
        """,
        (constitution_id, user_id, datetime.now(UTC).isoformat()),
    )
    await conn.commit()
    return True


async def toggle_star(constitution_id: str, user_id: str, is_starred: bool) -> bool:
    conn = await get_db()
    async with conn.execute(
        "SELECT 1 FROM constitutions WHERE id = ?", (constitution_id,)
    ) as cur:
        if await cur.fetchone() is None:
            return False

    await conn.execute(
        "INSERT OR IGNORE INTO constitution_analytics (constitution_id) VALUES (?)",
        (constitution_id,),
    )
    async with conn.execute(
        "SELECT 1 FROM constitution_stars WHERE constitution_id = ? AND user_id = ?",
        (constitution_id, user_id),
    ) as cur:
        existing = await cur.fetchone() is not None

    if is_starred and not existing:
        await conn.execute(
            "INSERT INTO constitution_stars (constitution_id, user_id, starred_at) VALUES (?, ?, ?)",
            (constitution_id, user_id, datetime.now(UTC).isoformat()),
        )
        await conn.execute(
            "UPDATE constitution_analytics SET stars = stars + 1 WHERE constitution_id = ?",
            (constitution_id,),
        )
        await conn.commit()
        return True
    if not is_starred and existing:
        await conn.execute(
            "DELETE FROM constitution_stars WHERE constitution_id = ? AND user_id = ?",
            (constitution_id, user_id),
        )
        await conn.execute(
            "UPDATE constitution_analytics SET stars = MAX(stars - 1, 0) WHERE constitution_id = ?",
            (constitution_id,),
        )
        await conn.commit()
        return True
    return False


async def record_use(
    constitution_id: str, mcp_server_id: Optional[str] = None
) -> bool:
    conn = await get_db()
    async with conn.execute(
        "SELECT 1 FROM constitutions WHERE id = ?", (constitution_id,)
    ) as cur:
        if await cur.fetchone() is None:
            return False

    await conn.execute(
        "INSERT OR IGNORE INTO constitution_analytics (constitution_id) VALUES (?)",
        (constitution_id,),
    )
    await conn.execute(
        "UPDATE constitution_analytics SET uses = uses + 1 WHERE constitution_id = ?",
        (constitution_id,),
    )
    if mcp_server_id:
        await conn.execute(
            "INSERT INTO constitution_uses (constitution_id, mcp_server_id, used_at) VALUES (?, ?, ?)",
            (constitution_id, mcp_server_id, datetime.now(UTC).isoformat()),
        )
    await conn.commit()
    return True


async def get_analytics_summary(constitution_id: str) -> Dict[str, Any]:
    conn = await get_db()
    async with conn.execute(
        """
        SELECT views, downloads, uses, stars
        FROM constitution_analytics
        WHERE constitution_id = ?
        """,
        (constitution_id,),
    ) as cur:
        basic = await cur.fetchone()

    if basic is None:
        return {"status": "not_found"}

    today = datetime.now(UTC).date()
    thirty_days_ago = today - timedelta(days=30)
    cutoff_iso = datetime(
        thirty_days_ago.year,
        thirty_days_ago.month,
        thirty_days_ago.day,
        tzinfo=UTC,
    ).isoformat()

    async with conn.execute(
        """
        SELECT substr(viewed_at, 1, 10) AS day, COUNT(*) AS count
        FROM constitution_views
        WHERE constitution_id = ? AND viewed_at >= ?
        GROUP BY day
        ORDER BY day ASC
        """,
        (constitution_id, cutoff_iso),
    ) as cur:
        rows = await cur.fetchall()

    days_dict: Dict[str, int] = {}
    cursor_day: date = thirty_days_ago
    while cursor_day <= today:
        days_dict[cursor_day.isoformat()] = 0
        cursor_day += timedelta(days=1)

    for row in rows:
        if row["day"] in days_dict:
            days_dict[row["day"]] = int(row["count"])

    engagement_score = (
        basic["views"] * 1
        + basic["downloads"] * 3
        + basic["stars"] * 5
        + basic["uses"] * 10
    ) / 100.0

    return {
        "status": "success",
        "views": basic["views"],
        "downloads": basic["downloads"],
        "uses": basic["uses"],
        "stars": basic["stars"],
        "views_trend": days_dict,
        "engagement_score": min(10.0, engagement_score),
    }


async def get_trending_constitutions_from_db(
    limit: int = 10, days: int = 7
) -> List[Dict[str, Any]]:
    conn = await get_db()
    cutoff_iso = (datetime.now(UTC) - timedelta(days=days)).isoformat()
    async with conn.execute(
        """
        SELECT
            c.id,
            c.title,
            c.description,
            c.author_id,
            c.created_at,
            COALESCE(a.views, 0) AS total_views,
            COALESCE(a.downloads, 0) AS total_downloads,
            COALESCE(a.stars, 0) AS total_stars,
            COALESCE(a.uses, 0) AS total_uses,
            (SELECT COUNT(*) FROM constitution_views v WHERE v.constitution_id = c.id AND v.viewed_at >= ?) AS recent_views,
            (SELECT COUNT(*) FROM constitution_downloads d WHERE d.constitution_id = c.id AND d.downloaded_at >= ?) AS recent_downloads,
            (SELECT COUNT(*) FROM constitution_stars s WHERE s.constitution_id = c.id AND s.starred_at >= ?) AS recent_stars
        FROM constitutions c
        LEFT JOIN constitution_analytics a ON c.id = a.constitution_id
        WHERE c.is_private = 0 AND c.is_unlisted = 0 AND c.status = 'approved'
        """,
        (cutoff_iso, cutoff_iso, cutoff_iso),
    ) as cur:
        rows = await cur.fetchall()

    results: List[Dict[str, Any]] = []
    for row in rows:
        async with conn.execute(
            "SELECT tag FROM constitution_tags WHERE constitution_id = ? ORDER BY tag ASC",
            (row["id"],),
        ) as tag_cur:
            tags = [r["tag"] for r in await tag_cur.fetchall()]
        trend_score = (
            row["recent_views"]
            + row["recent_downloads"] * 3
            + row["recent_stars"] * 5
        )
        results.append(
            {
                "id": row["id"],
                "title": row["title"],
                "description": row["description"],
                "author": row["author_id"] or "Anonymous",
                "created_at": row["created_at"],
                "tags": tags,
                "analytics": {
                    "views": row["total_views"],
                    "downloads": row["total_downloads"],
                    "stars": row["total_stars"],
                    "uses": row["total_uses"],
                    "recent": {
                        "views": row["recent_views"],
                        "downloads": row["recent_downloads"],
                        "stars": row["recent_stars"],
                    },
                    "trend_score": trend_score,
                },
            }
        )
    results.sort(key=lambda item: item["analytics"]["trend_score"], reverse=True)
    return results[:limit]
