from __future__ import annotations

from typing import Any, Dict

from .contracts import KernelInput


def normalize(kernel_input: KernelInput) -> Dict[str, Any]:
    message = (kernel_input.message or "").strip()
    lowered = message.lower()
    intent = "general"
    if "quem sou eu" in lowered or "who am i" in lowered:
        intent = "identity_lookup"
    elif "prefer" in lowered or "preferência" in lowered or "favorita" in lowered:
        intent = "preference_update_or_lookup"
    elif "quais tools" in lowered or "what tools" in lowered or "tool map" in lowered:
        intent = "tool_map_lookup"
    elif "fonte" in lowered or "document" in lowered or "knowledge" in lowered or "referência" in lowered:
        intent = "knowledge_lookup"

    return {
        "intent": intent,
        "message": message,
        "message_lower": lowered,
        "listening_device": kernel_input.listening_device,
        "client_device_id": kernel_input.client_device_id,
        "constraints": {"memory_first": True},
    }
