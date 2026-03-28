from __future__ import annotations

from typing import Any, Dict, List

from .contracts import KernelOutput


def respond(
    final_text: str,
    events: List[Dict[str, Any]],
    evidence: List[Dict[str, Any]],
    memory_writes: List[Dict[str, Any]],
) -> KernelOutput:
    return KernelOutput(
        final_text=final_text,
        events=events,
        evidence=evidence,
        memory_writes=memory_writes,
    )
