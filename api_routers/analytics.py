# api_routers/analytics.py
import hashlib
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status

from api_routers.auth import User, get_current_user, get_optional_current_user
from db.analytics_db import (
    get_analytics_summary,
    get_trending_constitutions_from_db,
    record_download,
    record_view,
    toggle_star,
)
from middleware.bot_detection import BotDetection, extract_client_ip
from middleware.ip_throttling import IPThrottler

router = APIRouter(tags=["analytics"])

ip_throttler = IPThrottler()
bot_detection = BotDetection()


async def analytics_protection(request: Request) -> Request:
    if not await bot_detection.check_request(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request identified as automated. Analytics actions blocked.",
        )
    return request


@router.post("/api/analytics/view/{constitution_id}", dependencies=[Depends(analytics_protection)])
async def record_view_endpoint(
    request: Request,
    constitution_id: str = Path(...),
    user: Optional[User] = Depends(get_optional_current_user),
):
    if not await ip_throttler.check_view_limit(request, constitution_id):
        return {
            "status": "throttled",
            "message": "View limit reached. Try again later.",
        }
    client_ip = extract_client_ip(request)
    ip_hash = hashlib.sha256(client_ip.encode("utf-8")).hexdigest()
    recorded = await record_view(
        constitution_id=constitution_id,
        user_id=user.username if user else None,
        ip_hash=ip_hash,
    )
    if not recorded:
        raise HTTPException(status_code=404, detail="Constitution not found")
    return {"status": "success"}


@router.post("/api/analytics/download/{constitution_id}", dependencies=[Depends(analytics_protection)])
async def record_download_endpoint(
    request: Request,
    constitution_id: str = Path(...),
    user: Optional[User] = Depends(get_optional_current_user),
):
    if not await ip_throttler.check_download_limit(request, constitution_id):
        return {
            "status": "throttled",
            "message": "Download limit reached. Try again later.",
        }
    recorded = await record_download(
        constitution_id=constitution_id,
        user_id=user.username if user else None,
    )
    if not recorded:
        raise HTTPException(status_code=404, detail="Constitution not found")
    return {"status": "success"}


@router.post("/api/analytics/star/{constitution_id}", dependencies=[Depends(analytics_protection)])
async def star_constitution_endpoint(
    request: Request,
    constitution_id: str = Path(...),
    user: User = Depends(get_current_user),
):
    if not await ip_throttler.check_star_limit(request):
        raise HTTPException(status_code=429, detail="Star rate limit reached")
    success = await toggle_star(
        constitution_id=constitution_id,
        user_id=user.username,
        is_starred=True,
    )
    return {"status": "success" if success else "unchanged"}


@router.delete("/api/analytics/star/{constitution_id}", dependencies=[Depends(analytics_protection)])
async def unstar_constitution_endpoint(
    constitution_id: str = Path(...),
    user: User = Depends(get_current_user),
):
    success = await toggle_star(
        constitution_id=constitution_id,
        user_id=user.username,
        is_starred=False,
    )
    return {"status": "success" if success else "unchanged"}


@router.get("/api/analytics/summary/{constitution_id}")
async def get_analytics_summary_endpoint(
    constitution_id: str = Path(...),
    user: Optional[User] = Depends(get_optional_current_user),
):
    summary = await get_analytics_summary(constitution_id)
    if summary.get("status") == "not_found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Constitution {constitution_id} not found",
        )
    return summary


@router.get("/api/analytics/trending")
async def get_trending_constitutions(
    limit: int = Query(10, ge=1, le=50),
    period: str = Query("week", pattern="^(day|week|month)$"),
):
    days = {"day": 1, "week": 7, "month": 30}[period]
    try:
        return await get_trending_constitutions_from_db(limit=limit, days=days)
    except Exception as exc:
        logging.error("Error getting trending constitutions: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get trending constitutions",
        ) from exc
