from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


MemorySource = Literal["user", "agent", "tool", "import", "system"]
MemoryStatus = Literal["active", "deprecated", "conflicting", "pending_validation"]

MEMORY_LAYERS = {
    "identity",
    "jarvis_core",
    "projects",
    "routines",
    "skills",
    "capabilities",
    "training",
    "tool_map",
    "routing_rules",
    "devices",
    "session_summaries",
}

CORE_BLOCK_TYPES = {
    "human",
    "persona",
    "policies",
    "routing",
    "tool_map_summary",
}


class MemoryRecord(BaseModel):
    id: UUID
    layer: str
    type: str
    content: Dict[str, Any]
    source: MemorySource
    confidence: float = Field(ge=0.0, le=1.0)
    tags: List[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    version: int = Field(ge=1)
    supersedes: Optional[UUID] = None
    status: MemoryStatus = "active"
    relations: List[Dict[str, Any]] = Field(default_factory=list)
    evidence_refs: List[Dict[str, Any]] = Field(default_factory=list)
    reason: Optional[str] = None
    dedup_key: str
    content_hash: str

    @field_validator("layer")
    @classmethod
    def _validate_layer(cls, value: str) -> str:
        normalized = (value or "").strip()
        if normalized not in MEMORY_LAYERS:
            raise ValueError(f"layer inválida: {value}")
        return normalized

    @field_validator("type")
    @classmethod
    def _validate_type(cls, value: str) -> str:
        normalized = (value or "").strip()
        if not normalized:
            raise ValueError("type é obrigatório")
        return normalized


class MemoryCreateResult(BaseModel):
    record: MemoryRecord
    action: Literal["created", "dedup", "conflicting"]
    requires_confirmation: bool = False
    message: str
