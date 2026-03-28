from __future__ import annotations

import inspect
import json
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Tuple

from src.memory import StructuredMemoryStore


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slug(value: str, fallback: str = "tool") -> str:
    raw = (value or "").strip().lower()
    cleaned = re.sub(r"[^a-z0-9]+", ".", raw).strip(".")
    return cleaned or fallback


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _short_doc(value: Any) -> str:
    text = inspect.getdoc(value) or ""
    if not text:
        return ""
    return text.strip().splitlines()[0].strip()


def _normalize_executor_scope(value: str) -> str:
    scope = (value or "").strip().lower()
    if scope in {"desktop", "mobile", "any"}:
        return scope
    return "any"


def _infer_executor_scope(tool_name: str) -> str:
    name = (tool_name or "").strip().lower()
    if name.startswith("desktop.") or name.startswith("desktop_") or "browser" in name:
        return "desktop"
    if name.startswith("mobile.") or name.startswith("mobile_") or any(
        token in name for token in ["phone", "call", "whatsapp"]
    ):
        return "mobile"
    if "send_file_to_mobile" in name:
        return "desktop"
    if "upload_file_to_desktop" in name:
        return "mobile"
    return "any"


def _infer_category(tool_name: str, source_kind: str) -> str:
    name = (tool_name or "").strip().lower()
    if source_kind == "mcp":
        return "mcp"
    if source_kind == "executor":
        return "executor"
    if "memory" in name:
        return "memory"
    if "knowledge" in name:
        return "knowledge"
    if "capability" in name or "tool_map" in name or "routine" in name or "skill" in name:
        return "governance"
    return "general"


def _infer_risk_gate(tool_name: str) -> Tuple[str, str]:
    name = (tool_name or "").strip().lower()
    high_tokens = ["delete", "drop", "reset", "danger", "irreversible"]
    medium_tokens = ["supersede", "deprecate", "upsert", "exec", "write", "shell"]
    if any(token in name for token in high_tokens):
        return "high", "master"
    if any(token in name for token in medium_tokens):
        return "medium", "confirm"
    return "low", "none"


def _schema_from_signature(fn: Any) -> Dict[str, Any]:
    try:
        sig = inspect.signature(fn)
    except Exception:
        return {}
    fields: Dict[str, Any] = {}
    for param in sig.parameters.values():
        if param.name in {"self", "cls"}:
            continue
        annotation = ""
        if param.annotation is not inspect._empty:
            annotation = getattr(param.annotation, "__name__", str(param.annotation))
        default = None if param.default is inspect._empty else param.default
        fields[param.name] = {
            "type": annotation or "any",
            "required": default is None and param.default is inspect._empty,
            "default": default,
        }
    return fields


def _tool_entry_from_callable(fn: Any) -> Dict[str, Any] | None:
    name = getattr(fn, "__name__", "") or getattr(fn, "name", "")
    tool_name = str(name or "").strip()
    if not tool_name:
        return None
    risk_level, gate = _infer_risk_gate(tool_name)
    return {
        "tool_name": tool_name,
        "category": _infer_category(tool_name, source_kind="python"),
        "description": _short_doc(fn),
        "input_schema": _schema_from_signature(fn),
        "output_schema": {},
        "risk_level": risk_level,
        "required_gate": gate,
        "executor_scope": _infer_executor_scope(tool_name),
        "examples": [],
        "status": "active",
        "last_validated_at": _utc_iso(),
        "source_kind": "python",
    }


def _iter_runtime_callables(toolkits: Iterable[Any]) -> Iterable[Any]:
    for toolkit in toolkits:
        tools = getattr(toolkit, "tools", None) or []
        for tool in tools:
            yield tool


def _parse_json_array_env(var_name: str) -> List[Dict[str, Any]]:
    raw = os.getenv(var_name, "").strip()
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except Exception:
        return []
    if not isinstance(parsed, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in parsed:
        if isinstance(item, dict):
            out.append(item)
    return out


def _mcp_entries_from_env() -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for item in _parse_json_array_env("MCP_TOOL_CATALOG_JSON"):
        tool_name = str(item.get("tool_name", "")).strip()
        if not tool_name:
            continue
        risk_level, gate = _infer_risk_gate(tool_name)
        entries.append(
            {
                "tool_name": tool_name,
                "category": str(item.get("category") or "mcp"),
                "description": str(item.get("description") or ""),
                "input_schema": item.get("input_schema") if isinstance(item.get("input_schema"), dict) else {},
                "output_schema": item.get("output_schema") if isinstance(item.get("output_schema"), dict) else {},
                "risk_level": str(item.get("risk_level") or risk_level),
                "required_gate": str(item.get("required_gate") or gate),
                "executor_scope": _normalize_executor_scope(str(item.get("executor_scope") or "any")),
                "examples": item.get("examples") if isinstance(item.get("examples"), list) else [],
                "status": "active",
                "last_validated_at": str(item.get("last_validated_at") or _utc_iso()),
                "source_kind": "mcp",
            }
        )

    csv_names = os.getenv("MCP_TOOL_NAMES", "").strip()
    if csv_names:
        for raw_name in csv_names.split(","):
            tool_name = raw_name.strip()
            if not tool_name:
                continue
            risk_level, gate = _infer_risk_gate(tool_name)
            entries.append(
                {
                    "tool_name": tool_name,
                    "category": "mcp",
                    "description": "MCP tool discovered via MCP_TOOL_NAMES.",
                    "input_schema": {},
                    "output_schema": {},
                    "risk_level": risk_level,
                    "required_gate": gate,
                    "executor_scope": _infer_executor_scope(tool_name),
                    "examples": [],
                    "status": "active",
                    "last_validated_at": _utc_iso(),
                    "source_kind": "mcp",
                }
            )
    return entries


def _executor_entries_from_defaults() -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = [
        {
            "tool_name": "desktop_browser_open_url",
            "category": "executor",
            "description": "Abertura de URL no executor desktop.",
            "input_schema": {"url": {"type": "str", "required": True}},
            "output_schema": {"ok": "bool", "evidence_ref": "str?"},
            "risk_level": "low",
            "required_gate": "none",
            "executor_scope": "desktop",
            "examples": ["desktop_browser_open_url(url='https://example.com')"],
            "status": "active",
            "last_validated_at": _utc_iso(),
            "source_kind": "executor",
        },
        {
            "tool_name": "mobile_call_start",
            "category": "executor",
            "description": "Enfileira início de chamada no executor mobile via DeviceHub.",
            "input_schema": {"contact": {"type": "str", "required": True}},
            "output_schema": {"ok": "bool", "job_id": "str", "status": "str"},
            "risk_level": "medium",
            "required_gate": "confirm",
            "executor_scope": "mobile",
            "examples": ["mobile_call_start(contact='Luana')"],
            "status": "active",
            "last_validated_at": _utc_iso(),
            "source_kind": "executor",
        },
        {
            "tool_name": "mobile_open_app",
            "category": "executor",
            "description": "Enfileira abertura de app no executor mobile.",
            "input_schema": {"app_package": {"type": "str", "required": True}},
            "output_schema": {"ok": "bool", "job_id": "str", "status": "str"},
            "risk_level": "medium",
            "required_gate": "confirm",
            "executor_scope": "mobile",
            "examples": ["mobile_open_app(app_package='com.linkedin.android')"],
            "status": "active",
            "last_validated_at": _utc_iso(),
            "source_kind": "executor",
        },
        {
            "tool_name": "mobile_send_notification",
            "category": "executor",
            "description": "Enfileira envio de notificação no executor mobile.",
            "input_schema": {"title": {"type": "str", "required": True}, "body": {"type": "str", "required": True}},
            "output_schema": {"ok": "bool", "job_id": "str", "status": "str"},
            "risk_level": "low",
            "required_gate": "none",
            "executor_scope": "mobile",
            "examples": ["mobile_send_notification(title='Lembrete', body='Reunião às 10h')"],
            "status": "active",
            "last_validated_at": _utc_iso(),
            "source_kind": "executor",
        },
    ]

    for item in _parse_json_array_env("EXECUTOR_TOOL_CATALOG_JSON"):
        tool_name = str(item.get("tool_name", "")).strip()
        if not tool_name:
            continue
        risk_level, gate = _infer_risk_gate(tool_name)
        entries.append(
            {
                "tool_name": tool_name,
                "category": str(item.get("category") or "executor"),
                "description": str(item.get("description") or ""),
                "input_schema": item.get("input_schema") if isinstance(item.get("input_schema"), dict) else {},
                "output_schema": item.get("output_schema") if isinstance(item.get("output_schema"), dict) else {},
                "risk_level": str(item.get("risk_level") or risk_level),
                "required_gate": str(item.get("required_gate") or gate),
                "executor_scope": _normalize_executor_scope(str(item.get("executor_scope") or "any")),
                "examples": item.get("examples") if isinstance(item.get("examples"), list) else [],
                "status": "active",
                "last_validated_at": str(item.get("last_validated_at") or _utc_iso()),
                "source_kind": "executor",
            }
        )
    return entries


def _upsert_tool_record(store: StructuredMemoryStore, item: Dict[str, Any]) -> str:
    tool_name = str(item.get("tool_name", "")).strip()
    if not tool_name:
        return "skipped"

    memory_type = f"tool.{_slug(tool_name)}"
    content = {
        "tool_name": tool_name,
        "category": str(item.get("category") or "general"),
        "description": str(item.get("description") or ""),
        "input_schema": item.get("input_schema") if isinstance(item.get("input_schema"), dict) else {},
        "output_schema": item.get("output_schema") if isinstance(item.get("output_schema"), dict) else {},
        "risk_level": str(item.get("risk_level") or "low").lower(),
        "required_gate": str(item.get("required_gate") or "none").lower(),
        "executor_scope": _normalize_executor_scope(str(item.get("executor_scope") or "any")),
        "examples": item.get("examples") if isinstance(item.get("examples"), list) else [],
        "status": "active",
        "last_validated_at": str(item.get("last_validated_at") or _utc_iso()),
        "source_kind": str(item.get("source_kind") or "python"),
    }
    tags = sorted(
        {
            "tool_map",
            f"category:{content['category']}",
            f"source:{content['source_kind']}",
            f"executor:{content['executor_scope']}",
        }
    )

    existing = store.get_latest_active(layer="tool_map", memory_type=memory_type)
    if existing is None:
        store.create_memory(
            layer="tool_map",
            type=memory_type,
            content=content,
            source="system",
            confidence=0.95,
            tags=tags,
            status="active",
            idempotency_key=None,
        )
        return "created"

    existing_content = existing.content if isinstance(existing.content, dict) else {}
    if _canonical(existing_content) == _canonical(content):
        return "unchanged"

    store.supersede_memory(
        memory_id=str(existing.id),
        content=content,
        reason="Tool Map loader synchronization.",
        source="system",
        confidence=0.95,
        tags=tags,
    )
    return "updated"


def sync_tool_map_inventory(store: StructuredMemoryStore, python_toolkits: List[Any]) -> Dict[str, Any]:
    entries: List[Dict[str, Any]] = []
    for tool in _iter_runtime_callables(python_toolkits):
        parsed = _tool_entry_from_callable(tool)
        if parsed is not None:
            entries.append(parsed)
    entries.extend(_mcp_entries_from_env())
    entries.extend(_executor_entries_from_defaults())

    deduped: Dict[str, Dict[str, Any]] = {}
    for entry in entries:
        key = str(entry.get("tool_name", "")).strip().lower()
        if not key:
            continue
        deduped[key] = entry

    stats = {"created": 0, "updated": 0, "unchanged": 0, "skipped": 0}
    for entry in sorted(deduped.values(), key=lambda item: item["tool_name"].lower()):
        action = _upsert_tool_record(store, entry)
        stats[action] = stats.get(action, 0) + 1

    return {
        "ok": True,
        "total_tools": len(deduped),
        "stats": stats,
        "sources": {
            "python": len(
                [i for i in deduped.values() if str(i.get("source_kind", "")).strip().lower() == "python"]
            ),
            "mcp": len([i for i in deduped.values() if str(i.get("source_kind", "")).strip().lower() == "mcp"]),
            "executor": len(
                [i for i in deduped.values() if str(i.get("source_kind", "")).strip().lower() == "executor"]
            ),
        },
        "synced_at": _utc_iso(),
    }
