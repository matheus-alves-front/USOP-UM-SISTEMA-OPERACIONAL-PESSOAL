from __future__ import annotations

from typing import Any, Dict, Optional

from src.memory import StructuredMemoryStore
from .master_mode import can_master_auto_approve, get_master_mode_state


IRREVERSIBLE_KEYWORDS = {
    "apagar",
    "delete",
    "remover",
    "formatar",
    "destruir",
    "drop",
    "truncate",
    "rm ",
    "rm -",
}
MEDIUM_RISK_KEYWORDS = {
    "editar",
    "patch",
    "diff",
    "mover",
    "move",
    "renomear",
    "escrever",
    "write",
    "atualizar",
    "modificar",
    "upload",
}


def apply_gate(normalized: Dict[str, Any], store: Optional[StructuredMemoryStore] = None) -> Dict[str, Any]:
    message = normalized.get("message_lower", "")
    irreversible = any(keyword in message for keyword in IRREVERSIBLE_KEYWORDS)
    medium_risk = any(keyword in message for keyword in MEDIUM_RISK_KEYWORDS)

    if irreversible:
        risk = "high"
    elif medium_risk:
        risk = "medium"
    else:
        risk = "low"

    requires_confirmation = risk in {"medium", "high"}
    gate = "confirm" if requires_confirmation else "none"
    auto_approved_by_master = False
    master_state: Dict[str, Any] = {
        "scope": str(normalized.get("listening_device") or "desktop"),
        "active": False,
        "enabled": False,
        "auto_approve_max_risk": "medium",
    }

    if store is not None:
        master_state = get_master_mode_state(store, scope=str(normalized.get("listening_device") or "desktop"))
        if requires_confirmation and can_master_auto_approve(
            master_state=master_state,
            risk_level=risk,
            irreversible=irreversible,
        ):
            requires_confirmation = False
            gate = "none"
            auto_approved_by_master = True

    if irreversible:
        requires_confirmation = True
        gate = "confirm"
        auto_approved_by_master = False

    return {
        "risk_level": risk,
        "irreversible": irreversible,
        "requires_confirmation": requires_confirmation,
        "gate": gate,
        "auto_approved_by_master": auto_approved_by_master,
        "master_mode": {
            "scope": master_state.get("scope"),
            "active": bool(master_state.get("active")),
            "auto_approve_max_risk": master_state.get("auto_approve_max_risk"),
            "expires_at": master_state.get("expires_at"),
        },
    }
