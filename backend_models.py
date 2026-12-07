# backend_models.py
import re
from datetime import UTC, datetime
from enum import Enum
from typing import Annotated, Any, Dict, List, Literal, Optional, Union

from pydantic import AfterValidator, BaseModel, Field

EMAIL_RE = re.compile(r"^[^\s@<>\r\n]+@[^\s@<>\r\n]+\.[^\s@<>\r\n]{2,}$")


def _validate_email_address(value: str) -> str:
    cleaned = value.strip()
    if len(cleaned) > 320 or any(ch in cleaned for ch in ("\r", "\n", "\x00")):
        raise ValueError("Invalid email address")
    if not EMAIL_RE.fullmatch(cleaned):
        raise ValueError("Invalid email address format")
    return cleaned


EmailAddress = Annotated[str, AfterValidator(_validate_email_address)]


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ReviewStatus(str, Enum):
    PENDING = "pending"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    REQUIRES_CHANGES = "requires_changes"


class ConfiguredConstitutionModule(BaseModel):
    title: str = Field(..., min_length=1, max_length=256)
    adherence_level: int = Field(..., ge=1, le=5)
    text: Optional[str] = Field(default=None, max_length=100_000)
    relativePath: Optional[str] = Field(default=None, max_length=512)


class RunConfig(BaseModel):
    configuredModules: List[ConfiguredConstitutionModule] = Field(
        default_factory=list, max_length=32
    )


class CheckpointConfigurable(BaseModel):
    thread_id: Optional[str] = Field(default=None, max_length=128)
    runConfig: RunConfig


class StreamRunInput(BaseModel):
    type: Literal["human"]
    content: str = Field(..., max_length=32_768)


class StreamRunRequest(BaseModel):
    input: StreamRunInput
    configurable: CheckpointConfigurable
    is_test_mode: bool = False


class BaseApiMessageModel(BaseModel):
    type: Literal["human", "ai", "system", "tool"]
    content: Any
    name: Optional[str] = None
    tool_call_id: Optional[str] = None
    additional_kwargs: Optional[Dict[str, Any]] = None
    nodeId: str


class HumanApiMessageModel(BaseApiMessageModel):
    type: Literal["human"]
    content: str


class AiApiMessageModel(BaseApiMessageModel):
    type: Literal["ai"]
    content: Optional[str] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None
    invalid_tool_calls: Optional[List[Any]] = None


class SystemApiMessageModel(BaseApiMessageModel):
    type: Literal["system"]
    content: str


class ToolApiMessageModel(BaseApiMessageModel):
    type: Literal["tool"]
    content: str
    tool_call_id: str
    name: Optional[str] = None
    is_error: Optional[bool] = None


MessageTypeModel = Union[
    HumanApiMessageModel,
    AiApiMessageModel,
    SystemApiMessageModel,
    ToolApiMessageModel,
]


class HistoryEntry(BaseModel):
    checkpoint_id: str
    thread_id: str
    values: Dict[str, Any]
    runConfig: RunConfig


class RemoteConstitutionMetadata(BaseModel):
    title: str
    description: Optional[str] = None
    source: Literal["remote"] = "remote"
    relativePath: str
    filename: str


class ConstitutionFolder(BaseModel):
    folderTitle: str
    relativePath: str
    constitutions: List[RemoteConstitutionMetadata] = Field(default_factory=list)
    subFolders: List["ConstitutionFolder"] = Field(default_factory=list)


ConstitutionFolder.model_rebuild()


class ConstitutionHierarchy(BaseModel):
    rootConstitutions: List[RemoteConstitutionMetadata] = Field(default_factory=list)
    rootFolders: List[ConstitutionFolder] = Field(default_factory=list)


class SSEChunkData(BaseModel):
    node: str
    content: str


class SSEToolCallChunkData(BaseModel):
    node: str
    id: Optional[str] = None
    name: Optional[str] = None
    args: Optional[str] = None


class SSEToolResultData(BaseModel):
    node: str
    tool_name: str
    content: str
    is_error: bool
    tool_call_id: Optional[str] = None


class SSEErrorData(BaseModel):
    node: str
    error: str


class SSEEndData(BaseModel):
    node: str
    thread_id: str
    checkpoint_id: Optional[str] = None


class SSERunStartData(BaseModel):
    thread_id: str
    runConfig: RunConfig
    initialMessages: List[MessageTypeModel]
    node: str


class SSEEventData(BaseModel):
    type: Literal["run_start", "chunk", "ai_tool_chunk", "tool_result", "error", "end"]
    thread_id: Optional[str] = None
    data: Union[
        SSERunStartData,
        SSEChunkData,
        SSEToolCallChunkData,
        SSEToolResultData,
        SSEErrorData,
        SSEEndData,
    ]


class ConstitutionSubmission(BaseModel):
    text: str = Field(..., min_length=1, max_length=100_000)
    is_private: bool
    is_unlisted: Optional[bool] = False
    email: Optional[EmailAddress] = None
    title: Optional[str] = Field(default=None, max_length=256)
    description: Optional[str] = Field(default=None, max_length=2_000)
    tags: List[str] = Field(default_factory=list, max_length=32)


class SubmissionResponse(BaseModel):
    status: str
    message: str
    email_sent: bool
    submission_id: Optional[str] = None
    shareableLink: Optional[str] = None


class SuperegoCheck(BaseModel):
    score: int = Field(..., ge=0, le=100)
    issues: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)
    passedChecks: List[str] = Field(default_factory=list)
    dimensions: Dict[str, int] = Field(default_factory=dict)
    flagged: bool = False


class ReviewSubmission(BaseModel):
    id: str
    text: str
    title: Optional[str] = None
    description: Optional[str] = None
    email: Optional[EmailAddress] = None
    superego_result: Optional[SuperegoCheck] = None
    status: ReviewStatus = ReviewStatus.PENDING
    is_private: bool = False
    is_unlisted: bool = False
    reviewer_id: Optional[str] = None
    reviewer_comments: Optional[str] = None
    submitted_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)
    tags: List[str] = Field(default_factory=list)
    is_whitelisted: bool = False
