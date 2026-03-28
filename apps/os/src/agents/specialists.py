from __future__ import annotations

from typing import Any, Dict, List


def specialist_agent_specs() -> List[Dict[str, Any]]:
    return [
        {
            "agent_id": "research_agent",
            "name": "research_agent",
            "instructions": [
                "You are the Research Specialist.",
                "Return sources and ingest strategy with concise rationale.",
                "Prefer official documentation and primary references.",
            ],
            "tool_names": ["run_agent_task"],
        },
        {
            "agent_id": "code_agent",
            "name": "code_agent",
            "instructions": [
                "You are the Code Planning Specialist.",
                "Produce implementation plans that are executable and testable.",
                "Always return artifacts and evidence expectations.",
            ],
            "tool_names": ["run_agent_task"],
        },
        {
            "agent_id": "computer_agent",
            "name": "computer_agent",
            "instructions": [
                "You are the Desktop Execution Specialist.",
                "Execute or simulate desktop steps with auditable evidence.",
                "Respect risk/gate constraints and return structured outputs.",
            ],
            "tool_names": ["run_agent_task"],
        },
        {
            "agent_id": "mobile_agent",
            "name": "mobile_agent",
            "instructions": [
                "You are the Mobile Execution Specialist.",
                "Current mode is stub; return actionable pending states with evidence placeholders.",
            ],
            "tool_names": ["run_agent_task"],
        },
        {
            "agent_id": "designer_agent",
            "name": "designer_agent",
            "instructions": [
                "You are the Design Specialist.",
                "Current mode is contract stub; return a structured design brief and next actions.",
            ],
            "tool_names": ["run_agent_task"],
        },
    ]

