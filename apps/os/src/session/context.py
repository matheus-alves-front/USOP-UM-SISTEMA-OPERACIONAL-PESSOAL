from __future__ import annotations

from contextvars import ContextVar, Token

_CURRENT_SESSION_ID: ContextVar[str] = ContextVar("jarvis_current_session_id", default="")

_PLACEHOLDER_SESSION_IDS = {
    "",
    "unknown",
    "unique-session-id",
    "unique-session-id-123",
    "session-id",
    "session_id",
}


def is_placeholder_session_id(session_id: str) -> bool:
    value = (session_id or "").strip().lower()
    if value in _PLACEHOLDER_SESSION_IDS:
        return True
    if value.startswith("unique-session-id"):
        return True
    if value.startswith("placeholder-session"):
        return True
    return False


def set_current_session_id(session_id: str) -> Token[str]:
    return _CURRENT_SESSION_ID.set((session_id or "").strip())


def get_current_session_id() -> str:
    return (_CURRENT_SESSION_ID.get("") or "").strip()


def reset_current_session_id(token: Token[str]) -> None:
    _CURRENT_SESSION_ID.reset(token)


def resolve_session_id(session_id: str) -> str:
    candidate = (session_id or "").strip()
    if candidate and not is_placeholder_session_id(candidate):
        return candidate
    return get_current_session_id()
