from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List


def utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class KernelInput:
    message: str
    user_id: str
    session_id: str
    listening_device: str
    client_device_id: str


@dataclass
class KernelEvent:
    step: str
    status: str
    details: Dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_iso)


@dataclass
class KernelOutput:
    final_text: str
    events: List[Dict[str, Any]]
    evidence: List[Dict[str, Any]]
    memory_writes: List[Dict[str, Any]]
