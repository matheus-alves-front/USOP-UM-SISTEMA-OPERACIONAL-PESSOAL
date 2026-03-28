from __future__ import annotations

from typing import Any, Dict, List


def _is_action_step(step: Dict[str, Any]) -> bool:
    required_capability = str(step.get("required_capability") or "").strip().lower()
    if required_capability in {"general.chat", "identity.lookup", "tool_map.lookup", "knowledge.lookup"}:
        return False
    return True


def _step_outcome(
    *,
    step: Dict[str, Any],
    route_status: str,
    gate_requires_confirmation: bool,
) -> Dict[str, Any]:
    required_capability = str(step.get("required_capability") or "general.chat").strip()
    step_id = str(step.get("step_id") or "")

    if route_status != "routed":
        return {
            "step_id": step_id,
            "name": str(step.get("name") or ""),
            "required_capability": required_capability,
            "executor_device": step.get("executor_device"),
            "executor_device_type": step.get("executor_device_type"),
            "status": "pending",
            "reason": str(step.get("route_reason") or "Executor indisponível."),
        }

    if gate_requires_confirmation and _is_action_step(step):
        return {
            "step_id": step_id,
            "name": str(step.get("name") or ""),
            "required_capability": required_capability,
            "executor_device": step.get("executor_device"),
            "executor_device_type": step.get("executor_device_type"),
            "status": "awaiting_confirmation",
            "reason": "Gate exige confirmação antes da execução.",
        }

    if _is_action_step(step):
        return {
            "step_id": step_id,
            "name": str(step.get("name") or ""),
            "required_capability": required_capability,
            "executor_device": step.get("executor_device"),
            "executor_device_type": step.get("executor_device_type"),
            "status": "ready",
            "reason": "Step elegível para execução por executor/device.",
        }

    return {
        "step_id": step_id,
        "name": str(step.get("name") or ""),
        "required_capability": required_capability,
        "executor_device": step.get("executor_device"),
        "executor_device_type": step.get("executor_device_type"),
        "status": "completed",
        "reason": "Step lógico concluído no pipeline de análise/resposta.",
    }


def execute_plan(
    *,
    normalized: Dict[str, Any],
    routed_plan: Dict[str, Any],
    gate_result: Dict[str, Any],
) -> Dict[str, Any]:
    steps = routed_plan.get("steps", []) if isinstance(routed_plan.get("steps"), list) else []
    gate_requires_confirmation = bool(gate_result.get("requires_confirmation", False))
    outcomes: List[Dict[str, Any]] = []
    pending_count = 0
    awaiting_count = 0
    completed_count = 0

    for step in steps:
        route_status = str(step.get("route_status") or "routed").strip().lower()
        outcome = _step_outcome(
            step=step,
            route_status=route_status,
            gate_requires_confirmation=gate_requires_confirmation,
        )
        outcomes.append(outcome)
        status = str(outcome.get("status") or "").strip().lower()
        if status == "pending":
            pending_count += 1
        elif status == "awaiting_confirmation":
            awaiting_count += 1
        elif status == "completed":
            completed_count += 1

    if awaiting_count > 0:
        overall_status = "awaiting_confirmation"
    elif pending_count > 0:
        overall_status = "pending"
    else:
        overall_status = "completed"

    return {
        "execution_mode": "step_orchestrated",
        "executor_device": routed_plan.get("default_executor", "desktop"),
        "gated": gate_requires_confirmation,
        "status": overall_status,
        "steps_total": len(steps),
        "steps_completed": completed_count,
        "steps_pending": pending_count,
        "steps_awaiting_confirmation": awaiting_count,
        "step_outcomes": outcomes,
        "evidence": [
            {
                "kind": "execution_router",
                "details": {
                    "executor": routed_plan.get("default_executor", "desktop"),
                    "steps": len(steps),
                    "pending": pending_count,
                    "awaiting_confirmation": awaiting_count,
                    "risk_level": gate_result.get("risk_level"),
                    "listening_device": normalized.get("listening_device"),
                },
            },
            {
                "kind": "execution_steps",
                "details": {
                    "status": overall_status,
                    "outcomes": outcomes,
                },
            },
        ],
    }
