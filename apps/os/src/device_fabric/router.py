from __future__ import annotations

import fnmatch
from typing import Any, Dict, List, Tuple

from src.memory import StructuredMemoryStore


RISK_ORDER = {"low": 1, "medium": 2, "high": 3, "critical": 4}


def _risk_rank(value: str) -> int:
    return RISK_ORDER.get((value or "").strip().lower(), 2)


def _normalize_device_type(value: str) -> str:
    raw = (value or "").strip().lower()
    if raw in {"desktop", "mobile"}:
        return raw
    return "desktop"


def _normalize_online_state(value: str) -> str:
    raw = (value or "").strip().lower()
    if raw in {"online", "offline"}:
        return raw
    return "offline"


def _parse_devices(store: StructuredMemoryStore) -> List[Dict[str, Any]]:
    rows = store.query_memories(layer="devices", status="active", limit=500)
    devices: List[Dict[str, Any]] = []
    for row in rows:
        content = row.content if isinstance(row.content, dict) else {}
        device_id = str(content.get("device_id", "")).strip()
        if not device_id:
            continue
        capabilities = content.get("supported_capabilities", [])
        if not isinstance(capabilities, list):
            capabilities = []
        devices.append(
            {
                "device_id": device_id,
                "type": _normalize_device_type(str(content.get("type", ""))),
                "online_state": _normalize_online_state(str(content.get("online_state", "offline"))),
                "trusted": bool(content.get("trusted", False)),
                "executor_endpoint": str(content.get("executor_endpoint", "")).strip() or None,
                "supported_capabilities": [str(item).strip() for item in capabilities if str(item).strip()],
                "last_seen_at": content.get("last_seen_at"),
            }
        )
    return devices


def _parse_rules(store: StructuredMemoryStore) -> List[Dict[str, Any]]:
    rows = store.query_memories(layer="routing_rules", status="active", limit=500)
    rules: List[Dict[str, Any]] = []
    for row in rows:
        content = row.content if isinstance(row.content, dict) else {}
        if content.get("enabled") is False:
            continue
        rules.append(
            {
                "rule_id": str(content.get("rule_id", row.type)).strip(),
                "capability_pattern": str(content.get("capability_pattern", "*")).strip() or "*",
                "preferred_executor": str(content.get("preferred_executor", "any")).strip().lower(),
                "fallback_executor": str(content.get("fallback_executor", "pending")).strip().lower(),
                "require_online": bool(content.get("require_online", True)),
                "risk_level_max": str(content.get("risk_level_max", "critical")).strip().lower(),
                "priority": int(content.get("priority", 100) or 100),
            }
        )
    rules.sort(key=lambda item: (item["priority"], item["rule_id"]))
    return rules


def _matches_rule(rule: Dict[str, Any], required_capability: str, risk_level: str) -> bool:
    capability = (required_capability or "general.chat").strip()
    pattern = rule.get("capability_pattern", "*")
    if not fnmatch.fnmatch(capability, pattern):
        return False
    max_risk = str(rule.get("risk_level_max", "critical")).strip().lower()
    return _risk_rank(risk_level) <= _risk_rank(max_risk)


def _capability_supported(device: Dict[str, Any], required_capability: str) -> bool:
    supported = device.get("supported_capabilities", [])
    if not supported:
        return True
    capability = (required_capability or "").strip()
    if "*" in supported:
        return True
    for item in supported:
        if fnmatch.fnmatch(capability, item):
            return True
    return False


def _virtual_defaults(listening_device: str) -> List[Dict[str, Any]]:
    listener = _normalize_device_type(listening_device)
    return [
        {
            "device_id": "desktop-local",
            "type": "desktop",
            "online_state": "online",
            "trusted": True,
            "executor_endpoint": "local://desktop",
            "supported_capabilities": ["*"],
            "last_seen_at": None,
        },
        {
            "device_id": "mobile-default",
            "type": "mobile",
            "online_state": "online" if listener == "mobile" else "offline",
            "trusted": True,
            "executor_endpoint": None,
            "supported_capabilities": ["mobile.*"],
            "last_seen_at": None,
        },
    ]


def _choose_candidate(
    *,
    candidates: List[Dict[str, Any]],
    preferred_executor: str,
    fallback_executor: str,
) -> Tuple[Dict[str, Any] | None, str]:
    if not candidates:
        return None, "Sem candidatos elegíveis para capability."

    # Specific device id
    for item in candidates:
        if item["device_id"] == preferred_executor:
            return item, "matched_device_id"

    # Executor type
    if preferred_executor in {"desktop", "mobile"}:
        typed = [item for item in candidates if item["type"] == preferred_executor]
        if typed:
            typed.sort(key=lambda d: (not d["trusted"], d["device_id"]))
            return typed[0], "matched_executor_type"

    # Any / fallback
    if preferred_executor in {"any", ""}:
        ranked = sorted(candidates, key=lambda d: (not d["trusted"], d["device_id"]))
        return ranked[0], "matched_any"

    # Fallback as executor type
    if fallback_executor in {"desktop", "mobile"}:
        typed = [item for item in candidates if item["type"] == fallback_executor]
        if typed:
            typed.sort(key=lambda d: (not d["trusted"], d["device_id"]))
            return typed[0], "matched_fallback_executor_type"

    ranked = sorted(candidates, key=lambda d: (not d["trusted"], d["device_id"]))
    return ranked[0], "fallback_any"


def _default_target_type(required_capability: str, listening_device: str) -> str:
    capability = (required_capability or "").strip().lower()
    if capability.startswith("mobile."):
        return "mobile"
    if capability.startswith("desktop."):
        return "desktop"
    return _normalize_device_type(listening_device)


def route_steps(
    *,
    store: StructuredMemoryStore,
    steps: List[Dict[str, Any]],
    listening_device: str,
    risk_level: str = "medium",
) -> Dict[str, Any]:
    devices = _parse_devices(store)
    if not devices:
        devices = _virtual_defaults(listening_device)
    rules = _parse_rules(store)

    routed_steps: List[Dict[str, Any]] = []
    for step in steps:
        required_capability = str(step.get("required_capability", "general.chat")).strip()
        eligible = [item for item in devices if _capability_supported(item, required_capability)]
        matched_rule = None
        selected = None
        selection_reason = ""

        for rule in rules:
            if not _matches_rule(rule, required_capability, risk_level):
                continue
            matched_rule = rule
            online_candidates = eligible
            if bool(rule.get("require_online", True)):
                online_candidates = [item for item in eligible if item["online_state"] == "online"]
            selected, selection_reason = _choose_candidate(
                candidates=online_candidates,
                preferred_executor=str(rule.get("preferred_executor", "any")),
                fallback_executor=str(rule.get("fallback_executor", "pending")),
            )
            break

        if matched_rule is None:
            target_type = _default_target_type(required_capability, listening_device)
            candidates = [item for item in eligible if item["online_state"] == "online" and item["type"] == target_type]
            selected, selection_reason = _choose_candidate(
                candidates=candidates,
                preferred_executor=target_type,
                fallback_executor="pending",
            )

        if selected is None:
            routed_steps.append(
                {
                    **step,
                    "executor_device": None,
                    "executor_device_type": None,
                    "route_status": "pending",
                    "route_reason": "Executor indisponível para capability requerida.",
                    "matched_rule_id": matched_rule.get("rule_id") if matched_rule else None,
                }
            )
            continue

        routed_steps.append(
            {
                **step,
                "executor_device": selected["device_id"],
                "executor_device_type": selected["type"],
                "route_status": "routed",
                "route_reason": selection_reason,
                "matched_rule_id": matched_rule.get("rule_id") if matched_rule else None,
            }
        )

    default_executor = "desktop"
    for item in routed_steps:
        if item.get("executor_device_type"):
            default_executor = str(item["executor_device_type"])
            break

    return {
        "default_executor": default_executor,
        "steps": routed_steps,
        "devices_seen": devices,
        "rules_seen": rules,
    }
