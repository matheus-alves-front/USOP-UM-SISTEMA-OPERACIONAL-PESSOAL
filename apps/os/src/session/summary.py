from __future__ import annotations

from typing import Any, Dict, Optional


def get_session_summary_payload(session: Any) -> Optional[Dict[str, Any]]:
    summary = getattr(session, "summary", None)
    if summary is None:
        return None
    text = getattr(summary, "summary", None)
    if not text:
        return None
    return {
        "summary": str(text),
        "updated_at": str(getattr(summary, "updated_at", "")),
    }
