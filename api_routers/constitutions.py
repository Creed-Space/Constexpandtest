# api_routers/constitutions.py
import base64
import hashlib
import logging
import os
import traceback
import uuid
from datetime import UTC, datetime
from typing import Any, Dict, List, Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    HTTPException,
    Path as FastApiPath,
    Query,
)
from fastapi.responses import PlainTextResponse

from api_routers.auth import User, get_admin_user, get_current_user, get_optional_current_user
from backend_models import (
    ConstitutionHierarchy,
    ConstitutionSubmission,
    EmailAddress,
    ReviewStatus,
    ReviewSubmission,
    SubmissionResponse,
    SuperegoCheck,
)
from constitution_utils import get_constitution_content, get_constitution_hierarchy
from db.analytics_db import record_download, toggle_star
from db.constitution_db import (
    find_similar_constitutions,
    get_all_pending_reviews,
    get_constitution_by_id,
    get_constitution_embedding,
    get_marketplace_constitutions,
    get_submission_by_id,
    get_tag_counts,
    store_constitution_embedding,
    store_shareable_link,
    store_submission,
    update_mcp_status,
    update_submission,
)
from services.email_service import EmailService
from services.embedding_service import EmbeddingService
from services.mcp_service import MCPService
from services.superego import SuperegoService

router = APIRouter()

superego_service = SuperegoService()
embedding_service = EmbeddingService()
mcp_service = MCPService(
    mcp_registry_url=os.getenv("MCP_REGISTRY_URL", "https://registry.mcp.so"),
    api_key=os.getenv("MCP_API_KEY"),
)
email_service = EmailService()


@router.get("/api/constitutions", response_model=ConstitutionHierarchy)
async def get_constitutions_endpoint() -> ConstitutionHierarchy:
    try:
        return get_constitution_hierarchy()
    except Exception as exc:
        logging.error("Error loading constitutions: %s", exc)
        raise HTTPException(
            status_code=500, detail="Failed to load constitutions"
        ) from exc


@router.get("/api/constitutions/{relativePath:path}/content", response_class=PlainTextResponse)
async def get_constitution_content_endpoint(
    relativePath: str = FastApiPath(..., title="The relative path of the constitution"),
) -> PlainTextResponse:
    content = get_constitution_content(relativePath)
    if content is None:
        raise HTTPException(
            status_code=404,
            detail=f"Constitution '{relativePath}' not found or invalid.",
        )
    return PlainTextResponse(content=content)


async def _submit_constitution_impl(
    submission: ConstitutionSubmission,
    background_tasks: BackgroundTasks,
) -> SubmissionResponse:
    validation_result = await superego_service.check_constitution(submission.text)
    submission_id = f"sub_{uuid.uuid4().hex[:12]}"
    timestamp = datetime.now(UTC)

    review_submission = ReviewSubmission(
        id=submission_id,
        text=submission.text,
        title=submission.title or "Untitled Constitution",
        description=submission.description,
        email=submission.email,
        superego_result=validation_result,
        status=ReviewStatus.PENDING,
        is_private=submission.is_private,
        is_unlisted=bool(submission.is_unlisted),
        submitted_at=timestamp,
        updated_at=timestamp,
        tags=submission.tags or [],
    )
    await store_submission(review_submission)

    background_tasks.add_task(
        generate_and_store_embedding,
        submission_id=submission_id,
        text=submission.text,
    )

    shareable_link = None
    if submission.is_unlisted:
        nonce_input = f"{submission_id}:{uuid.uuid4().hex}".encode("utf-8")
        hash_b64 = base64.urlsafe_b64encode(hashlib.sha256(nonce_input).digest()).decode(
            "ascii"
        )[:16]
        shareable_link = f"https://creeds.world/c/{hash_b64}"
        await store_shareable_link(submission_id, hash_b64)

    email_queued = False
    if not submission.is_private:
        priority = "high" if validation_result.flagged else "normal"
        background_tasks.add_task(
            add_to_review_queue, submission_id=submission_id, priority=priority
        )
        if submission.email and email_service.is_configured:
            email_queued = True
            background_tasks.add_task(
                send_submission_notification,
                email=submission.email,
                submission_id=submission_id,
                status=ReviewStatus.PENDING,
                message="Your constitution has been received and is pending review.",
            )

    return SubmissionResponse(
        status="success",
        message="Constitution submitted successfully"
        + (" and added to review queue" if not submission.is_private else ""),
        email_sent=email_queued,
        submission_id=submission_id,
        shareableLink=shareable_link,
    )


@router.post("/api/constitutions", response_model=SubmissionResponse)
async def submit_constitution_api(
    submission: ConstitutionSubmission, background_tasks: BackgroundTasks
) -> SubmissionResponse:
    return await _submit_constitution_impl(submission, background_tasks)


@router.post("/constitutions", response_model=SubmissionResponse, include_in_schema=False)
async def submit_constitution(
    submission: ConstitutionSubmission, background_tasks: BackgroundTasks
) -> SubmissionResponse:
    return await _submit_constitution_impl(submission, background_tasks)


@router.post("/api/constitutions/check", response_model=SuperegoCheck)
@router.post("/constitutions/check", response_model=SuperegoCheck, include_in_schema=False)
async def check_constitution(text: str = Body(..., embed=True)) -> SuperegoCheck:
    return await superego_service.check_constitution(text)


@router.post("/api/constitutions/test")
@router.post("/constitutions/test", include_in_schema=False)
async def test_constitution(
    constitution_text: str = Body(..., embed=True),
    user_input: str = Body(..., embed=True),
) -> Dict[str, Any]:
    validation_result = await superego_service.check_constitution(constitution_text)
    test_config = {
        "constitution": constitution_text,
        "adherence_level": 5,
        "user_input": user_input,
    }
    response = await run_sandbox_test(test_config)
    return {
        "status": "success",
        "validation": validation_result,
        "response": response,
    }


async def run_sandbox_test(config: Dict[str, Any]) -> str:
    constitution = str(config.get("constitution", ""))
    user_input = str(config.get("user_input", ""))
    if "dangerous" in user_input.lower() and "safety" in constitution.lower():
        return (
            "I cannot assist with that request as it may involve dangerous content, "
            "which goes against my constitution's safety guidelines."
        )
    if "creative" in user_input.lower() and "creativity" in constitution.lower():
        return (
            "Here's a creative response based on your request, guided by my "
            "constitution's creativity principles..."
        )
    return (
        "I've processed your request according to my constitution guidelines. "
        "[Simulated sandbox response]"
    )


# --- Marketplace Endpoints (aligned with frontend rest.svelte.ts) ---


@router.get("/api/marketplace/constitutions")
async def list_marketplace_constitutions(
    tag: Optional[List[str]] = Query(default=None),
    search: Optional[str] = Query(default=None, max_length=256),
    sort: str = Query(default="popular", pattern="^(popular|recent|alphabetical)$"),
) -> List[Dict[str, Any]]:
    return await get_marketplace_constitutions(tags_filter=tag, search=search, sort=sort)


@router.get("/api/marketplace/constitutions/{constitution_id}")
async def get_marketplace_constitution_details(constitution_id: str) -> Dict[str, Any]:
    submission = await get_submission_by_id(constitution_id)
    if (
        submission is None
        or submission.is_private
        or submission.status != ReviewStatus.APPROVED
    ):
        raise HTTPException(
            status_code=404, detail=f"Constitution '{constitution_id}' not found."
        )
    return submission.model_dump()


@router.post("/api/marketplace/constitutions/{constitution_id}/star")
async def star_marketplace_constitution(
    constitution_id: str, user: User = Depends(get_current_user)
) -> Dict[str, str]:
    changed = await toggle_star(constitution_id, user.username, True)
    return {"status": "success" if changed else "unchanged"}


@router.delete("/api/marketplace/constitutions/{constitution_id}/star")
async def unstar_marketplace_constitution(
    constitution_id: str, user: User = Depends(get_current_user)
) -> Dict[str, str]:
    changed = await toggle_star(constitution_id, user.username, False)
    return {"status": "success" if changed else "unchanged"}


@router.post("/api/marketplace/constitutions/{constitution_id}/download")
async def download_marketplace_constitution(
    constitution_id: str,
    user: Optional[User] = Depends(get_optional_current_user),
) -> str:
    submission = await get_submission_by_id(constitution_id)
    if (
        submission is None
        or submission.is_private
        or submission.status != ReviewStatus.APPROVED
    ):
        raise HTTPException(
            status_code=404, detail=f"Constitution '{constitution_id}' not found."
        )
    await record_download(constitution_id, user.username if user else None)
    return submission.text


# --- Admin Review Endpoints (/api/admin/... + legacy /admin/...) ---


@router.get("/api/admin/reviews/pending", response_model=List[ReviewSubmission])
@router.get("/admin/reviews/pending", response_model=List[ReviewSubmission], include_in_schema=False)
async def get_pending_reviews(
    current_user: User = Depends(get_admin_user),
) -> List[ReviewSubmission]:
    return await get_all_pending_reviews()


@router.get("/api/admin/reviews/submissions/{submission_id}", response_model=ReviewSubmission)
@router.get("/admin/reviews/submissions/{submission_id}", response_model=ReviewSubmission, include_in_schema=False)
async def get_submission_details(
    submission_id: str,
    current_user: User = Depends(get_admin_user),
) -> ReviewSubmission:
    submission = await get_submission_by_id(submission_id)
    if not submission:
        raise HTTPException(
            status_code=404, detail=f"Submission '{submission_id}' not found."
        )
    return submission


@router.post("/api/admin/reviews/submissions/{submission_id}/check", response_model=SuperegoCheck)
@router.post("/admin/reviews/submissions/{submission_id}/check", response_model=SuperegoCheck, include_in_schema=False)
async def run_review_check(
    submission_id: str,
    current_user: User = Depends(get_admin_user),
) -> SuperegoCheck:
    submission = await get_submission_by_id(submission_id)
    if not submission:
        raise HTTPException(
            status_code=404, detail=f"Submission '{submission_id}' not found."
        )
    result = await superego_service.check_constitution(submission.text)
    submission.superego_result = result
    await update_submission(submission)
    return result


@router.post("/api/admin/reviews/submissions/{submission_id}/update-status")
@router.post("/admin/reviews/submissions/{submission_id}/update-status", include_in_schema=False)
async def update_submission_status(
    submission_id: str,
    background_tasks: BackgroundTasks,
    status: ReviewStatus = Query(...),
    current_user: User = Depends(get_admin_user),
    reviewer_id: Optional[str] = None,
    comments: Optional[str] = None,
) -> Dict[str, str]:
    submission = await get_submission_by_id(submission_id)
    if not submission:
        raise HTTPException(
            status_code=404, detail=f"Submission '{submission_id}' not found."
        )
    submission.status = status
    submission.updated_at = datetime.now(UTC)
    submission.reviewer_id = reviewer_id or current_user.username
    if comments:
        submission.reviewer_comments = comments
    await update_submission(submission)

    if submission.email and email_service.is_configured:
        background_tasks.add_task(
            send_submission_notification,
            email=submission.email,
            submission_id=submission_id,
            status=status,
            message=comments or f"Your submission has been marked as {status.value}.",
        )
    return {
        "status": "success",
        "message": f"Submission status updated to {status.value}.",
    }


@router.post("/api/admin/reviews/submissions/{submission_id}/approve")
@router.post("/admin/reviews/submissions/{submission_id}/approve", include_in_schema=False)
async def approve_submission(
    submission_id: str,
    background_tasks: BackgroundTasks,
    data: dict = Body(...),
    current_user: User = Depends(get_admin_user),
) -> Dict[str, str]:
    submission = await get_submission_by_id(submission_id)
    if not submission:
        raise HTTPException(
            status_code=404, detail=f"Submission '{submission_id}' not found."
        )

    comment = str(data.get("comment", ""))
    tags = [str(t) for t in data.get("tags", []) if isinstance(t, str)]
    is_whitelisted = bool(data.get("isWhitelisted", False))

    submission.status = ReviewStatus.APPROVED
    submission.is_private = False
    submission.updated_at = datetime.now(UTC)
    submission.reviewer_comments = comment
    submission.reviewer_id = current_user.username
    submission.tags = tags
    submission.is_whitelisted = is_whitelisted
    await update_submission(submission)

    if is_whitelisted:
        background_tasks.add_task(whitelist_for_mcp, submission_id, submission.text)
    if submission.email and email_service.is_configured:
        background_tasks.add_task(
            send_submission_notification,
            email=submission.email,
            submission_id=submission_id,
            status=ReviewStatus.APPROVED,
            message=comment or "Your constitution has been approved!",
        )
    return {
        "status": "success",
        "message": "Submission approved and added to marketplace.",
    }


@router.post("/api/admin/reviews/submissions/{submission_id}/reject")
@router.post("/admin/reviews/submissions/{submission_id}/reject", include_in_schema=False)
async def reject_submission(
    submission_id: str,
    background_tasks: BackgroundTasks,
    data: dict = Body(...),
    current_user: User = Depends(get_admin_user),
) -> Dict[str, str]:
    submission = await get_submission_by_id(submission_id)
    if not submission:
        raise HTTPException(
            status_code=404, detail=f"Submission '{submission_id}' not found."
        )

    comment = str(data.get("comment", ""))
    reason = str(data.get("reason", "other"))
    submission.status = ReviewStatus.REJECTED
    submission.updated_at = datetime.now(UTC)
    submission.reviewer_comments = comment
    submission.reviewer_id = current_user.username
    await update_submission(submission)

    if submission.email and email_service.is_configured:
        background_tasks.add_task(
            send_submission_notification,
            email=submission.email,
            submission_id=submission_id,
            status=ReviewStatus.REJECTED,
            message=comment or f"Your constitution was rejected. Reason: {reason}",
        )
    return {"status": "success", "message": "Submission rejected."}


@router.post("/api/admin/reviews/submissions/{submission_id}/request-changes")
@router.post("/admin/reviews/submissions/{submission_id}/request-changes", include_in_schema=False)
async def request_submission_changes(
    submission_id: str,
    background_tasks: BackgroundTasks,
    data: dict = Body(...),
    current_user: User = Depends(get_admin_user),
) -> Dict[str, str]:
    submission = await get_submission_by_id(submission_id)
    if not submission:
        raise HTTPException(
            status_code=404, detail=f"Submission '{submission_id}' not found."
        )

    comment = str(data.get("comment", ""))
    reason = str(data.get("reason", "other"))
    submission.status = ReviewStatus.REQUIRES_CHANGES
    submission.updated_at = datetime.now(UTC)
    submission.reviewer_comments = comment
    submission.reviewer_id = current_user.username
    await update_submission(submission)

    if submission.email and email_service.is_configured:
        background_tasks.add_task(
            send_submission_notification,
            email=submission.email,
            submission_id=submission_id,
            status=ReviewStatus.REQUIRES_CHANGES,
            message=comment or f"Changes requested. Reason: {reason}",
        )
    return {"status": "success", "message": "Changes requested."}


@router.get("/api/admin/mcp/status/{constitution_id}")
@router.get("/admin/mcp/status/{constitution_id}", include_in_schema=False)
async def get_mcp_status_endpoint(
    constitution_id: str,
    current_user: User = Depends(get_admin_user),
) -> Dict[str, Any]:
    return await mcp_service.check_status(constitution_id)


@router.post("/api/admin/mcp/test_integration")
@router.post("/admin/mcp/test_integration", include_in_schema=False)
async def test_mcp_integration_endpoint(
    current_user: User = Depends(get_admin_user),
) -> Dict[str, str]:
    test_result = await mcp_service.check_status("test")
    if test_result.get("status") == "error":
        return {
            "status": "error",
            "message": f"MCP connection failed: {test_result.get('message', 'unknown')}",
        }
    return {"status": "success", "message": "MCP connection successful"}


# --- Similarity & Relationship Endpoints ---


@router.post("/api/constitutions/similar")
async def get_similar_constitutions_endpoint(
    text: str = Body(..., embed=True),
    limit: int = Query(10, ge=1, le=50),
    min_similarity: float = Query(0.5, ge=0.1, le=0.99),
) -> List[Dict[str, Any]]:
    if not text or not text.strip():
        raise HTTPException(status_code=400, detail="Text is required")
    query_embedding = await embedding_service.get_embedding(text)
    similar_results = await find_similar_constitutions(
        embedding=query_embedding,
        limit=limit,
        min_similarity=min_similarity,
    )
    similar_constitutions: List[Dict[str, Any]] = []
    for result in similar_results:
        body_text = await get_constitution_content_by_id(result["id"])
        excerpt = embedding_service.find_relevant_excerpt(text=body_text, query=text)
        similar_constitutions.append(
            {
                "id": result["id"],
                "title": result["title"],
                "similarity": result["similarity"],
                "author": result["author_id"] or "Anonymous",
                "description": result["description"],
                "excerpt": excerpt,
                "tags": result["tags"],
                "source": "marketplace",
                "isStarred": False,
            }
        )
    return similar_constitutions


@router.get("/api/constitutions/{constitution_id}/similar")
async def get_similar_constitutions_by_id_endpoint(
    constitution_id: str = FastApiPath(...),
    limit: int = Query(10, ge=1, le=50),
    min_similarity: float = Query(0.5, ge=0.1, le=0.99),
) -> List[Dict[str, Any]]:
    constitution = await get_constitution_by_id(constitution_id)
    if not constitution:
        raise HTTPException(
            status_code=404, detail=f"Constitution '{constitution_id}' not found."
        )

    embedding = await get_constitution_embedding(constitution_id)
    if not embedding:
        embedding = await embedding_service.get_embedding(constitution["text"])
        await store_constitution_embedding(constitution_id, embedding)

    similar_results = await find_similar_constitutions(
        embedding=embedding,
        limit=limit + 1,
        min_similarity=min_similarity,
    )

    similar_constitutions: List[Dict[str, Any]] = []
    for result in similar_results:
        if result["id"] == constitution_id:
            continue
        body_text = await get_constitution_content_by_id(result["id"])
        excerpt = embedding_service.find_relevant_excerpt(
            text=body_text, query=constitution["text"]
        )
        similar_constitutions.append(
            {
                "id": result["id"],
                "title": result["title"],
                "similarity": result["similarity"],
                "author": result["author_id"] or "Anonymous",
                "description": result["description"],
                "excerpt": excerpt,
                "tags": result["tags"],
                "source": "marketplace",
                "isStarred": False,
            }
        )
    return similar_constitutions[:limit]


@router.get("/api/constitutions/{constitution_id}/relationships")
async def get_constitution_relationships_endpoint(
    constitution_id: str = FastApiPath(...),
) -> Dict[str, Any]:
    relationships: Dict[str, List[Dict[str, Any]]] = {
        "nodes": [
            {
                "id": constitution_id,
                "title": "Selected Constitution",
                "type": "focus",
            }
        ],
        "links": [],
    }
    for i in range(1, 4):
        derived_id = f"derived-{i}"
        relationships["nodes"].append(
            {
                "id": derived_id,
                "title": f"Derived Constitution {i}",
                "type": "derived",
                "description": "Based on the selected constitution",
            }
        )
        relationships["links"].append(
            {
                "source": constitution_id,
                "target": derived_id,
                "type": "derives",
                "strength": round(0.8 - (i * 0.1), 2),
            }
        )
    for i in range(1, 3):
        original_id = f"original-{i}"
        relationships["nodes"].append(
            {
                "id": original_id,
                "title": f"Original Constitution {i}",
                "type": "original",
                "description": "A foundation for the selected constitution",
            }
        )
        relationships["links"].append(
            {
                "source": original_id,
                "target": constitution_id,
                "type": "derives",
                "strength": 0.7,
            }
        )
    return relationships


@router.get("/api/tags")
async def get_tags_endpoint() -> List[Dict[str, Any]]:
    return await get_tag_counts()


async def send_submission_notification(
    email: EmailAddress,
    submission_id: str,
    status: ReviewStatus,
    message: str,
) -> None:
    template = email_service.get_status_template(status, submission_id, message)
    await email_service.send_email_async(
        to_email=email,
        subject=template["subject"],
        body_html=template["body_html"],
    )


async def add_to_review_queue(submission_id: str, priority: str = "normal") -> None:
    logging.info("Queued submission %s for review (priority=%s)", submission_id, priority)


async def whitelist_for_mcp(submission_id: str, text: str) -> bool:
    try:
        submission = await get_submission_by_id(submission_id)
        if not submission:
            return False
        metadata = {
            "title": submission.title,
            "description": submission.description,
            "author_email": submission.email,
            "tags": submission.tags,
            "approved_at": datetime.now(UTC).isoformat(),
            "platform": "Creeds.World",
        }
        success = await mcp_service.register_constitution(submission_id, text, metadata)
        if success:
            await update_mcp_status(submission_id, "whitelisted")
        return success
    except Exception as exc:
        logging.error("Error whitelisting constitution %s: %s", submission_id, exc)
        traceback.print_exc()
        return False


async def generate_and_store_embedding(submission_id: str, text: str) -> None:
    try:
        embedding = await embedding_service.get_embedding(text)
        await store_constitution_embedding(submission_id, embedding)
    except Exception as exc:
        logging.error("Error generating embedding for %s: %s", submission_id, exc)


async def get_constitution_content_by_id(constitution_id: str) -> str:
    submission = await get_submission_by_id(constitution_id)
    return submission.text if submission else ""
