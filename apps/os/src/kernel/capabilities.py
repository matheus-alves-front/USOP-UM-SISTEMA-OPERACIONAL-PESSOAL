from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from src.memory import StructuredMemoryStore


def _slug(value: str) -> str:
    return (
        (value or "")
        .strip()
        .lower()
        .replace(" ", ".")
        .replace("/", ".")
        .replace("-", ".")
    )


def _required_capability(normalized: Dict[str, Any]) -> str:
    intent = str(normalized.get("intent", "general")).strip()
    message = str(normalized.get("message_lower", "")).strip()

    if intent == "identity_lookup":
        return "identity.lookup"
    if intent == "preference_update_or_lookup":
        return "memory.preference"
    if intent == "knowledge_lookup":
        return "knowledge.lookup"
    if intent == "tool_map_lookup":
        return "tool_map.lookup"
    if any(token in message for token in ["mcp", "integração", "integracao", "conector"]):
        return "integration.mcp.setup"
    if any(token in message for token in ["abra ", "abrir ", "open ", "navegue", "navegar"]):
        if any(target in message for target in ["http", "site", "linkedin", "browser", "navegador"]):
            return "desktop.browser.open_url"
    if any(token in message for token in ["pesquise", "pesquisar", "search"]) and any(
        token in message for token in ["web", "site", "internet", "google", "resuma", "resumir"]
    ):
        return "desktop.browser.open_url"
    if any(token in message for token in ["ligue", "ligar", "call", "telefonar"]):
        return "mobile.call.start"
    if any(token in message for token in ["edite", "editar", "patch", "diff"]) and any(
        token in message for token in ["arquivo", "file"]
    ):
        return "desktop.fs.patch"
    if any(token in message for token in ["shell", "terminal", "comando", "execute comando", "rode ", "rodar "]):
        return "desktop.shell.run"
    if any(token in message for token in ["arquivo", "file"]) and any(
        token in message for token in ["pc", "computador", "desktop"]
    ):
        return "desktop.fs.read_file"
    if any(token in message for token in ["enviar", "mandar", "send"]) and any(
        token in message for token in ["celular", "mobile", "telefone"]
    ):
        return "desktop_send_file_to_mobile"
    if any(token in message for token in ["upload", "subir"]) and any(
        token in message for token in ["desktop", "pc", "computador"]
    ):
        return "mobile_upload_file_to_desktop"
    if "quais tools" in message or "what tools" in message or "tool map" in message:
        return "tool_map.lookup"
    return "general.chat"


def _record_capability_id(record: Any) -> str:
    if isinstance(getattr(record, "content", None), dict):
        raw = str(record.content.get("capability_id", "")).strip()
        if raw:
            return raw
    raw_type = str(getattr(record, "type", "")).strip()
    if raw_type.startswith("capability."):
        return raw_type[len("capability.") :]
    return raw_type


def _record_lifecycle_status(record: Any) -> str:
    content_status = ""
    if isinstance(getattr(record, "content", None), dict):
        content_status = str(record.content.get("status", "")).strip().lower()
    if content_status in {"active", "pending", "deprecated"}:
        return content_status
    memory_status = str(getattr(record, "status", "")).strip().lower()
    if memory_status == "pending_validation":
        return "pending"
    if memory_status == "deprecated":
        return "deprecated"
    return "active"


def _register_pending_capability(store: StructuredMemoryStore, capability_id: str) -> Optional[str]:
    try:
        write = store.create_memory(
            layer="capabilities",
            type=f"capability.{_slug(capability_id)}",
            content={
                "capability_id": capability_id,
                "description": "Capability ainda não validada para execução segura.",
                "required_tools": [],
                "executor_scope": "any",
                "risk_level": "unknown",
                "gate": "none",
                "status": "pending",
                "smoke_test_ref": None,
                "evidence_ref": None,
                "validated_at": None,
            },
            source="system",
            confidence=0.8,
            tags=["capability", "pending", "auto_gap_detection"],
            status="pending_validation",
            idempotency_key=f"capability-gap:{capability_id}",
        )
        return str(write.record.id)
    except Exception:
        return None


def capability_check(store: StructuredMemoryStore, normalized: Dict[str, Any]) -> Dict[str, Any]:
    active_caps = store.query_memories(layer="capabilities", status="active", limit=300)
    pending_caps = store.query_memories(layer="capabilities", status="pending_validation", limit=300)

    active_ids = sorted(
        {
            _record_capability_id(cap)
            for cap in active_caps
            if _record_capability_id(cap) and _record_lifecycle_status(cap) == "active"
        }
    )
    pending_ids = sorted(
        {
            _record_capability_id(cap)
            for cap in pending_caps
            if _record_capability_id(cap) and _record_lifecycle_status(cap) == "pending"
        }
    )

    required = _required_capability(normalized)
    has_required = required in set(active_ids) or (required == "general.chat" and not active_ids)

    pending_registered = False
    pending_memory_id: Optional[str] = None
    if not has_required and required not in set(pending_ids):
        pending_memory_id = _register_pending_capability(store, required)
        pending_registered = pending_memory_id is not None
        if pending_registered:
            pending_ids = sorted(set(pending_ids + [required]))

    return {
        "required_capability": required,
        "known_capabilities": active_ids,
        "pending_capabilities": pending_ids,
        "has_required_capability": has_required,
        "status": "active" if has_required else "pending",
        "pending_registered": pending_registered,
        "pending_memory_id": pending_memory_id,
    }


def _find_latest_capability_record(store: StructuredMemoryStore, capability_id: str) -> Any:
    rows = store.query_memories(layer="capabilities", status=None, limit=500)
    hits = [row for row in rows if _record_capability_id(row) == capability_id]
    if not hits:
        return None
    hits.sort(key=lambda row: (row.updated_at, row.version), reverse=True)
    return hits[0]


def _has_smoke_training(store: StructuredMemoryStore, smoke_test_ref: str) -> bool:
    ref = (smoke_test_ref or "").strip()
    if not ref:
        return False
    if ref.startswith("training.bootstrap."):
        return True
    hits = store.query_memories(layer="training", type=ref, status=None, limit=5)
    return bool(hits)


def capability_health_report(store: StructuredMemoryStore, capability_id: str) -> Dict[str, Any]:
    capability = (capability_id or "").strip()
    if not capability:
        return {"ok": False, "capability_id": capability, "status": "invalid"}

    record = _find_latest_capability_record(store, capability)
    if record is None:
        return {
            "ok": False,
            "capability_id": capability,
            "status": "missing",
            "registry_status": "missing",
            "smoke_linked": False,
            "evidence_linked": False,
        }

    content = record.content if isinstance(record.content, dict) else {}
    registry_status = _record_lifecycle_status(record)
    smoke_test_ref = str(content.get("smoke_test_ref") or "").strip()
    evidence_ref = str(content.get("evidence_ref") or "").strip()
    validated_at = content.get("validated_at")
    smoke_linked = bool(smoke_test_ref)
    evidence_linked = bool(evidence_ref)
    smoke_training_found = _has_smoke_training(store, smoke_test_ref)
    has_validation_stamp = bool(str(validated_at or "").strip())

    ok = (
        registry_status == "active"
        and smoke_linked
        and evidence_linked
        and smoke_training_found
        and has_validation_stamp
    )
    return {
        "ok": ok,
        "capability_id": capability,
        "status": "ok" if ok else "fail",
        "registry_status": registry_status,
        "risk_level": str(content.get("risk_level") or "unknown"),
        "gate": str(content.get("gate") or "none"),
        "smoke_test_ref": smoke_test_ref or None,
        "smoke_training_found": smoke_training_found,
        "evidence_ref": evidence_ref or None,
        "validated_at": validated_at,
        "smoke_linked": smoke_linked,
        "evidence_linked": evidence_linked,
    }


def critical_capability_ids(store: StructuredMemoryStore) -> List[str]:
    configured = os.getenv("CRITICAL_CAPABILITY_IDS", "tool_map.lookup")
    ids = {item.strip() for item in configured.split(",") if item.strip()}

    rows = store.query_memories(layer="capabilities", status=None, limit=500)
    for row in rows:
        content = row.content if isinstance(row.content, dict) else {}
        risk_level = str(content.get("risk_level", "")).strip().lower()
        if risk_level in {"high", "critical"}:
            cap_id = _record_capability_id(row)
            if cap_id:
                ids.add(cap_id)
    return sorted(ids)


def critical_capability_health(store: StructuredMemoryStore) -> Dict[str, Any]:
    ids = critical_capability_ids(store)
    reports = [capability_health_report(store, capability_id=item) for item in ids]
    return {
        "ok": all(bool(item.get("ok")) for item in reports) if reports else True,
        "checked_count": len(reports),
        "critical_capabilities": reports,
    }
