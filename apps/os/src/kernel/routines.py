from __future__ import annotations

from typing import Any, Dict, List

from src.memory import StructuredMemoryStore


def evaluate_routines(store: StructuredMemoryStore, normalized: Dict[str, Any]) -> List[Dict[str, Any]]:
    message = normalized.get("message_lower", "")
    triggered: List[Dict[str, Any]] = []

    routine_rows = store.query_memories(layer="routines", status="active", limit=200)
    for row in routine_rows:
        content = row.content if isinstance(row.content, dict) else {}
        routine_id = str(content.get("routine_id", row.type)).strip() or row.type
        trigger = str(content.get("trigger", "manual")).strip().lower()
        if trigger == "session_start" and bool(normalized.get("session_start", False)):
            triggered.append({"routine_id": routine_id, "status": "triggered", "trigger": trigger})
        elif trigger == "manual" and routine_id and routine_id.lower() in message:
            triggered.append({"routine_id": routine_id, "status": "triggered", "trigger": trigger})

    if "bom dia" in message:
        triggered.append({"routine_id": "morning_briefing_placeholder", "status": "triggered"})
    return triggered
