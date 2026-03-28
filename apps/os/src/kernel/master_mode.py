from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from src.memory import StructuredMemoryStore


_RISK_ORDER = {"low": 1, "medium": 2, "high": 3, "critical": 4}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _slug(value: str, fallback: str = "desktop") -> str:
    raw = (value or "").strip().lower()
    cleaned = re.sub(r"[^a-z0-9]+", ".", raw).strip(".")
    return cleaned or fallback


def _memory_type(scope: str) -> str:
    return f"master_mode.{_slug(scope, 'desktop')}"


def _parse_iso(value: str) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text)
    except Exception:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _normalize_risk(value: str, default: str = "medium") -> str:
    level = (value or "").strip().lower()
    if level in _RISK_ORDER:
        return level
    return default


def _hash_pin(pin: str) -> str:
    return hashlib.sha256((pin or "").encode("utf-8")).hexdigest()


def _sanitize_state(content: Dict[str, Any], record_id: str | None = None) -> Dict[str, Any]:
    now = _utc_now()
    enabled = bool(content.get("enabled", False))
    expires_at = _parse_iso(str(content.get("expires_at") or ""))
    is_active = bool(enabled and expires_at is not None and expires_at > now)
    return {
        "record_id": record_id,
        "scope": str(content.get("scope") or "desktop"),
        "enabled": enabled,
        "active": is_active,
        "ttl_seconds": int(content.get("ttl_seconds") or 0),
        "activated_at": content.get("activated_at"),
        "expires_at": content.get("expires_at"),
        "deactivated_at": content.get("deactivated_at"),
        "auto_approve_max_risk": _normalize_risk(str(content.get("auto_approve_max_risk") or "medium"), "medium"),
        "reason": content.get("reason"),
        "updated_at": content.get("updated_at"),
        "has_pin": bool((content.get("pin_hash") or "").strip()),
    }


def get_master_mode_state(store: StructuredMemoryStore, scope: str = "desktop") -> Dict[str, Any]:
    target_scope = _slug(scope, "desktop")
    row = store.get_latest_active(layer="jarvis_core", memory_type=_memory_type(target_scope))
    if row is None:
        return {
            "record_id": None,
            "scope": target_scope,
            "enabled": False,
            "active": False,
            "ttl_seconds": 0,
            "activated_at": None,
            "expires_at": None,
            "deactivated_at": None,
            "auto_approve_max_risk": "medium",
            "reason": "not_configured",
            "updated_at": None,
            "has_pin": False,
        }
    content = row.content if isinstance(row.content, dict) else {}
    return _sanitize_state(content, record_id=str(row.id))


def activate_master_mode(
    store: StructuredMemoryStore,
    *,
    scope: str,
    ttl_seconds: int,
    pin: str,
    auto_approve_max_risk: str = "medium",
) -> Dict[str, Any]:
    target_scope = _slug(scope, "desktop")
    if not (pin or "").strip():
        raise ValueError("pin é obrigatório")
    pin_text = (pin or "").strip()
    if len(pin_text) < 4:
        raise ValueError("pin deve ter ao menos 4 caracteres")

    ttl = int(ttl_seconds or 0)
    if ttl <= 0:
        raise ValueError("ttl_seconds deve ser > 0")
    ttl = max(60, min(ttl, 24 * 3600))
    risk_level = _normalize_risk(auto_approve_max_risk, "medium")

    now = _utc_now()
    expires_at = now + timedelta(seconds=ttl)
    content = {
        "scope": target_scope,
        "enabled": True,
        "ttl_seconds": ttl,
        "activated_at": _utc_iso(now),
        "expires_at": _utc_iso(expires_at),
        "deactivated_at": None,
        "auto_approve_max_risk": risk_level,
        "pin_hash": _hash_pin(pin_text),
        "reason": "manual_activate",
        "updated_at": _utc_iso(now),
    }

    current = store.get_latest_active(layer="jarvis_core", memory_type=_memory_type(target_scope))
    if current is None:
        created = store.create_memory(
            layer="jarvis_core",
            type=_memory_type(target_scope),
            content=content,
            source="tool",
            confidence=1.0,
            tags=["master_mode", f"scope:{target_scope}", "state:enabled"],
            idempotency_key=None,
        )
        return _sanitize_state(created.record.content if isinstance(created.record.content, dict) else content, str(created.record.id))

    updated = store.supersede_memory(
        memory_id=str(current.id),
        content=content,
        reason="Master mode activated.",
        source="tool",
        confidence=1.0,
        tags=["master_mode", f"scope:{target_scope}", "state:enabled"],
    )
    return _sanitize_state(updated.record.content if isinstance(updated.record.content, dict) else content, str(updated.record.id))


def deactivate_master_mode(
    store: StructuredMemoryStore,
    *,
    scope: str,
    pin: str,
) -> Dict[str, Any]:
    target_scope = _slug(scope, "desktop")
    current = store.get_latest_active(layer="jarvis_core", memory_type=_memory_type(target_scope))
    if current is None:
        return {
            "record_id": None,
            "scope": target_scope,
            "enabled": False,
            "active": False,
            "ttl_seconds": 0,
            "activated_at": None,
            "expires_at": None,
            "deactivated_at": _utc_iso(_utc_now()),
            "auto_approve_max_risk": "medium",
            "reason": "already_disabled",
            "updated_at": _utc_iso(_utc_now()),
            "has_pin": False,
        }

    content = dict(current.content if isinstance(current.content, dict) else {})
    expected_hash = str(content.get("pin_hash") or "").strip()
    provided_pin = (pin or "").strip()
    if expected_hash and _hash_pin(provided_pin) != expected_hash:
        raise ValueError("pin inválido")

    now = _utc_now()
    content.update(
        {
            "scope": target_scope,
            "enabled": False,
            "deactivated_at": _utc_iso(now),
            "reason": "manual_deactivate",
            "updated_at": _utc_iso(now),
        }
    )
    updated = store.supersede_memory(
        memory_id=str(current.id),
        content=content,
        reason="Master mode deactivated.",
        source="tool",
        confidence=1.0,
        tags=["master_mode", f"scope:{target_scope}", "state:disabled"],
    )
    return _sanitize_state(updated.record.content if isinstance(updated.record.content, dict) else content, str(updated.record.id))


def can_master_auto_approve(
    *,
    master_state: Dict[str, Any],
    risk_level: str,
    irreversible: bool,
) -> bool:
    if irreversible:
        return False
    if not bool(master_state.get("active")):
        return False
    configured_max = _normalize_risk(str(master_state.get("auto_approve_max_risk") or "medium"), "medium")
    current_risk = _normalize_risk(risk_level, "low")
    return _RISK_ORDER.get(current_risk, 99) <= _RISK_ORDER.get(configured_max, 0)


def master_mode_history(store: StructuredMemoryStore, scope: str = "desktop", limit: int = 20) -> Dict[str, Any]:
    target_scope = _slug(scope, "desktop")
    rows = store.query_memories(layer="jarvis_core", type=_memory_type(target_scope), status=None, limit=max(1, min(limit, 200)))
    items = []
    for row in rows:
        content = row.content if isinstance(row.content, dict) else {}
        entry = _sanitize_state(content, str(row.id))
        entry["created_at"] = row.created_at.isoformat()
        entry["version"] = row.version
        items.append(entry)
    items.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    return {"scope": target_scope, "count": len(items), "items": items}

