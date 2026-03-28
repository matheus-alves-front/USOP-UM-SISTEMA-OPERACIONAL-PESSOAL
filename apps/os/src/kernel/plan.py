from __future__ import annotations

from typing import Any, Dict, List


def build_plan(normalized: Dict[str, Any], capability_result: Dict[str, Any]) -> List[Dict[str, Any]]:
    required_capability = capability_result.get("required_capability", "general.chat")
    return [
        {
            "step_id": "s1",
            "name": "analyze_request",
            "required_capability": required_capability,
        },
        {
            "step_id": "s2",
            "name": "produce_response",
            "required_capability": "general.chat",
        },
    ]
