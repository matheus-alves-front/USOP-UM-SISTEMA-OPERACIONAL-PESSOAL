from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.device_fabric import route_steps
from src.memory import StructuredMemoryStore


def route_plan(
    normalized: Dict[str, Any],
    plan: List[Dict[str, Any]],
    store: Optional[StructuredMemoryStore] = None,
) -> Dict[str, Any]:
    if store is None:
        message = normalized.get("message_lower", "")
        default_executor = "desktop"
        if "celular" in message or "mobile" in message:
            default_executor = "mobile"

        routed_steps = []
        for step in plan:
            routed_steps.append(
                {
                    **step,
                    "executor_device": default_executor,
                    "executor_device_type": default_executor,
                    "route_status": "routed",
                    "route_reason": "legacy_fallback",
                    "matched_rule_id": None,
                }
            )
        return {"default_executor": default_executor, "steps": routed_steps, "devices_seen": [], "rules_seen": []}

    return route_steps(
        store=store,
        steps=plan,
        listening_device=str(normalized.get("listening_device", "desktop")),
        risk_level=str(normalized.get("risk_level", "medium")),
    )
