"""Strict Pydantic schemas for CrisisSense emergency triage."""

from typing import Literal, Optional
from pydantic import BaseModel, Field, field_validator


UrgencyLevel = Literal["Critical", "High", "Medium", "Low"]
IncidentStatus = Literal["Pending", "Confirmed", "Rejected"]
OperatorAction = Literal["Confirm", "Edit", "Reject"]

_NULL_LIKE_STRINGS = {"unknown", "none", "null", "n/a", "na", "not specified", "unspecified", ""}


def _normalize_optional_text(value: Optional[str]) -> Optional[str]:
    """Convert blank or placeholder strings like 'Unknown' into None."""
    if value is None:
        return None
    cleaned = value.strip()
    if cleaned.lower() in _NULL_LIKE_STRINGS:
        return None
    return cleaned


class TriageExtraction(BaseModel):
    """Schema-validated emergency extraction produced by Gemini."""

    language: str = Field(
        ...,
        min_length=1,
        description="Detected language or script mix (e.g., 'English', 'Hindi', 'Romanized Bengali', 'Hinglish').",
    )
    location: Optional[str] = Field(
        default=None,
        description="Explicitly stated location only. MUST be null if absent or ambiguous; never guess.",
    )
    people_count: Optional[int] = Field(
        default=None,
        ge=0,
        description="Explicitly stated or directly countable number of affected people. MUST be null if absent.",
    )
    injuries: Optional[str] = Field(
        default=None,
        description="Explicitly mentioned injuries or medical conditions. MUST be null if not stated.",
    )
    resources_needed: list[str] = Field(
        default_factory=list,
        description="List of specific emergency resources requested or clearly needed (e.g., 'ambulance', 'rescue boat').",
    )
    urgency: UrgencyLevel = Field(
        ...,
        description="Triage urgency level: Critical, High, Medium, or Low.",
    )
    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Extraction confidence score between 0.0 and 1.0.",
    )
    reason: str = Field(
        ...,
        min_length=1,
        description="Concise 1-sentence explanation justifying the urgency and verification status.",
    )
    needs_human_verification: bool = Field(
        ...,
        description="True if confidence < 0.7, location is null, or message is unclear, suspicious, or a likely prank.",
    )

    @field_validator("location", "injuries", mode="before")
    @classmethod
    def sanitize_optional_strings(cls, value: Optional[str]) -> Optional[str]:
        return _normalize_optional_text(value)

    @field_validator("resources_needed", mode="before")
    @classmethod
    def sanitize_resources(cls, value: object) -> list[str]:
        if value is None:
            return []
        if isinstance(value, list):
            cleaned: list[str] = []
            for item in value:
                text = str(item).strip()
                if text and text.lower() not in _NULL_LIKE_STRINGS and text not in cleaned:
                    cleaned.append(text)
            return cleaned
        return []


class SingleTriageRequest(BaseModel):
    """Request body for triaging a single citizen message."""

    message: str = Field(..., min_length=1, max_length=4000)

    @field_validator("message")
    @classmethod
    def message_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Message cannot be blank.")
        return stripped


class BulkTriageRequest(BaseModel):
    """Request body for triaging newline-separated citizen messages."""

    messages_text: str = Field(..., min_length=1, max_length=50000)

    @field_validator("messages_text")
    @classmethod
    def must_contain_at_least_one_line(cls, value: str) -> str:
        lines = [line.strip() for line in value.splitlines() if line.strip()]
        if not lines:
            raise ValueError("Provide at least one non-empty message line.")
        return value


class IncidentUpdateRequest(BaseModel):
    """Operator PATCH payload supporting Confirm, Edit, and Reject actions."""

    action: OperatorAction
    location: Optional[str] = None
    people_count: Optional[int] = Field(default=None, ge=0)
    urgency: Optional[UrgencyLevel] = None
    injuries: Optional[str] = None
    resources_needed: Optional[list[str]] = None

    @field_validator("location", "injuries", mode="before")
    @classmethod
    def sanitize_edit_strings(cls, value: Optional[str]) -> Optional[str]:
        return _normalize_optional_text(value)

    @field_validator("resources_needed", mode="before")
    @classmethod
    def sanitize_edit_resources(cls, value: Optional[list[str]]) -> Optional[list[str]]:
        if value is None:
            return None
        cleaned: list[str] = []
        for item in value:
            text = str(item).strip()
            if text and text.lower() not in _NULL_LIKE_STRINGS and text not in cleaned:
                cleaned.append(text)
        return cleaned


class IncidentRecord(BaseModel):
    """Stored incident returned by the API."""

    id: int
    raw_message_masked: str
    language: str
    location: Optional[str] = None
    people_count: Optional[int] = None
    injuries: Optional[str] = None
    resources_needed: list[str]
    urgency: UrgencyLevel
    confidence: float
    reason: str
    needs_human_verification: bool
    status: IncidentStatus
    created_at: str
    updated_at: str


class BulkTriageResponse(BaseModel):
    """Response for bulk triage requests."""

    count: int
    incidents: list[IncidentRecord]
