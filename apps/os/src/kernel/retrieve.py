from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from src.knowledge import KnowledgeManager
from src.memory import StructuredMemoryStore


def _truncate(value: Any, max_len: int = 480) -> str:
    text = str(value)
    if len(text) <= max_len:
        return text
    return f"{text[:max_len]}..."


def _context_max_chars(default: int = 1800) -> int:
    raw = os.getenv("KERNEL_CONTEXT_MAX_CHARS", "").strip()
    if raw.isdigit() and int(raw) > 200:
        return int(raw)
    return default


def retrieve(
    store: StructuredMemoryStore,
    normalized: Dict[str, Any],
    session_summary: Optional[str] = None,
    knowledge: Optional[KnowledgeManager] = None,
) -> Dict[str, Any]:
    core_blocks = store.get_core_blocks()
    identity = store.get_identity_snapshot()
    knowledge_hits: List[Dict[str, Any]] = []
    tool_map_hits: List[Dict[str, Any]] = []
    capability_hits: List[Dict[str, Any]] = []
    device_hits: List[Dict[str, Any]] = []
    routing_rule_hits: List[Dict[str, Any]] = []

    context_lines = []
    intent = str(normalized.get("intent", "general"))
    if intent == "identity_lookup":
        if identity is not None:
            context_lines.append(f"- identity.profile: {_truncate(identity.content, 260)}")
        context_lines.append("Instrução: responda em até 1 frase curta, sem listar políticas internas.")
    else:
        message_lower = str(normalized.get("message_lower", "")).strip()
        tool_map_sensitive = intent == "tool_map_lookup" or any(
            token in message_lower for token in ["tool map", "quais tools", "what tools", "capability", "capacidade"]
        )
        knowledge_sensitive = intent == "knowledge_lookup" or any(
            token in message_lower
            for token in [
                "fonte",
                "source",
                "referência",
                "reference",
                "document",
                "artigo",
                "manual",
                "docs",
                "knowledge",
            ]
        )
        device_sensitive = any(
            token in message_lower
            for token in [
                "device",
                "devices",
                "dispositivo",
                "executor",
                "roteamento",
                "routing",
                "mobile",
                "desktop",
            ]
        )

        if tool_map_sensitive:
            tool_rows = store.query_memories(layer="tool_map", status="active", limit=120)
            cap_active = store.query_memories(layer="capabilities", status="active", limit=120)
            cap_pending = store.query_memories(layer="capabilities", status="pending_validation", limit=120)

            for row in tool_rows:
                if not isinstance(row.content, dict):
                    continue
                raw_tool_name = str(row.content.get("tool_name", "")).strip()
                row_type = str(row.type).strip()
                if not raw_tool_name and not row_type.startswith("tool."):
                    continue
                tool_name = raw_tool_name or row_type[len("tool.") :]
                tool_map_hits.append(
                    {
                        "tool_name": tool_name,
                        "category": str(row.content.get("category", "general")),
                        "risk_level": str(row.content.get("risk_level", "unknown")),
                        "required_gate": str(row.content.get("required_gate", "none")),
                        "executor_scope": str(row.content.get("executor_scope", "any")),
                        "status": str(row.content.get("status", "active")),
                    }
                )

            for row in cap_active:
                if not isinstance(row.content, dict):
                    continue
                capability_hits.append(
                    {
                        "capability_id": str(row.content.get("capability_id", row.type)),
                        "status": str(row.content.get("status", "active")),
                        "executor_scope": str(row.content.get("executor_scope", "any")),
                    }
                )
            for row in cap_pending:
                if not isinstance(row.content, dict):
                    continue
                capability_hits.append(
                    {
                        "capability_id": str(row.content.get("capability_id", row.type)),
                        "status": str(row.content.get("status", "pending")),
                        "executor_scope": str(row.content.get("executor_scope", "any")),
                    }
                )

        if knowledge_sensitive and knowledge is not None and knowledge.enabled:
            active_knowledge = store.query_memories(
                layer="training",
                type=None,
                status="active",
                limit=500,
            )
            collections = set(knowledge.default_collections())
            for row in active_knowledge:
                if isinstance(row.content, dict):
                    if str(row.content.get("ingest_mode", "")).strip() == "":
                        continue
                    collection = str(row.content.get("collection", "")).strip()
                    if collection:
                        collections.add(collection)
            knowledge_hits = knowledge.search(
                query=str(normalized.get("message", "")),
                collections=sorted(collections),
                limit=3,
                include_inactive=False,
            )

        if device_sensitive:
            device_rows = store.query_memories(layer="devices", status="active", limit=120)
            routing_rows = store.query_memories(layer="routing_rules", status="active", limit=120)
            for row in device_rows:
                if not isinstance(row.content, dict):
                    continue
                device_id = str(row.content.get("device_id", "")).strip()
                if not device_id:
                    continue
                device_hits.append(
                    {
                        "device_id": device_id,
                        "type": str(row.content.get("type", "desktop")),
                        "online_state": str(row.content.get("online_state", "offline")),
                        "trusted": bool(row.content.get("trusted", False)),
                        "executors": row.content.get("executors", []),
                    }
                )
            for row in routing_rows:
                if not isinstance(row.content, dict):
                    continue
                if row.content.get("enabled") is False:
                    continue
                routing_rule_hits.append(
                    {
                        "rule_id": str(row.content.get("rule_id", row.type)),
                        "capability_pattern": str(row.content.get("capability_pattern", "*")),
                        "preferred_executor": str(row.content.get("preferred_executor", "any")),
                        "fallback_executor": str(row.content.get("fallback_executor", "pending")),
                        "priority": int(row.content.get("priority", 100) or 100),
                    }
                )

        if core_blocks:
            context_lines.append("Core blocks:")
            for key in sorted(core_blocks.keys()):
                context_lines.append(f"- {key}: {_truncate(core_blocks[key], 260)}")
        if tool_map_hits:
            context_lines.append("Tool map (consultável):")
            for item in sorted(tool_map_hits, key=lambda x: x["tool_name"])[:20]:
                context_lines.append(
                    "- tool={tool} category={cat} risk={risk} gate={gate} executor={exec} status={status}".format(
                        tool=item["tool_name"],
                        cat=item["category"],
                        risk=item["risk_level"],
                        gate=item["required_gate"],
                        exec=item["executor_scope"],
                        status=item["status"],
                    )
                )
        if capability_hits:
            context_lines.append("Capability registry:")
            for item in sorted(capability_hits, key=lambda x: x["capability_id"])[:20]:
                context_lines.append(
                    "- capability={cap} status={status} executor={exec}".format(
                        cap=item["capability_id"],
                        status=item["status"],
                        exec=item["executor_scope"],
                    )
                )
        if device_hits:
            context_lines.append("Device registry:")
            for item in sorted(device_hits, key=lambda x: x["device_id"])[:20]:
                context_lines.append(
                    "- device={device} type={dtype} online={online} trusted={trusted} executors={execs}".format(
                        device=item["device_id"],
                        dtype=item["type"],
                        online=item["online_state"],
                        trusted=item["trusted"],
                        execs=item["executors"],
                    )
                )
        if routing_rule_hits:
            context_lines.append("Routing rules:")
            for item in sorted(routing_rule_hits, key=lambda x: (x["priority"], x["rule_id"]))[:20]:
                context_lines.append(
                    "- rule={rule} pattern={pattern} preferred={preferred} fallback={fallback} priority={priority}".format(
                        rule=item["rule_id"],
                        pattern=item["capability_pattern"],
                        preferred=item["preferred_executor"],
                        fallback=item["fallback_executor"],
                        priority=item["priority"],
                    )
                )
        if identity is not None:
            context_lines.append(f"- identity.profile: {_truncate(identity.content, 260)}")
        if session_summary:
            context_lines.append(f"- session_summary: {_truncate(session_summary, 260)}")
        if knowledge_hits:
            context_lines.append("Knowledge chunks (grounding obrigatório):")
            for idx, hit in enumerate(knowledge_hits, start=1):
                meta = hit.get("meta_data", {}) if isinstance(hit.get("meta_data"), dict) else {}
                source_ref = _truncate(meta.get("source_ref", "unknown"), 120)
                collection = _truncate(hit.get("collection", "unknown"), 80)
                snippet = _truncate(hit.get("content", ""), 240)
                context_lines.append(
                    f"- k{idx} [{collection}] source={source_ref} chunk=\"{snippet}\""
                )
            context_lines.append(
                "Instrução: responda apenas com base nos chunks acima quando usar knowledge; "
                "se não forem suficientes, admita limitação e sugira ingestão/pesquisa."
            )
        elif knowledge_sensitive:
            context_lines.append(
                "Instrução: sem chunks de knowledge suficientes, admita limitação factual "
                "e sugira ingestão (URL/arquivo/texto) antes de afirmar fatos externos."
            )
        if tool_map_sensitive:
            context_lines.append(
                "Instrução: para perguntas sobre tools/capabilities, responda com inventário objetivo "
                "(nome, risco, gate, executor, status), sem inventar tools ausentes."
            )
        context_lines.append("Instrução: responda de forma objetiva e acionável.")

    context_text = ""
    if context_lines:
        context_text = "Contexto de memória persistida (use como fatos):\n" + "\n".join(context_lines)
        max_chars = _context_max_chars()
        if len(context_text) > max_chars:
            context_text = context_text[: max_chars - 32] + "\n[contexto resumido por limite]"

    return {
        "core_blocks": core_blocks,
        "identity": identity.model_dump(mode="json") if identity is not None else None,
        "session_summary": session_summary,
        "knowledge_hits": knowledge_hits,
        "tool_map_hits": tool_map_hits,
        "capability_hits": capability_hits,
        "device_hits": device_hits,
        "routing_rule_hits": routing_rule_hits,
        "context_text": context_text,
        "retrieved_layers": ["jarvis_core", "identity"]
        + (["session_summaries"] if session_summary else [])
        + (["tool_map", "capabilities"] if (tool_map_hits or capability_hits) else [])
        + (["devices", "routing_rules"] if (device_hits or routing_rule_hits) else [])
        + (["knowledge"] if knowledge_hits else []),
    }
