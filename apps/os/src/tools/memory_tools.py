from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from agno.tools.toolkit import Toolkit

from src.memory import CORE_BLOCK_TYPES, StructuredMemoryStore


def _parse_tags(tags_csv: str) -> List[str]:
    if not tags_csv:
        return []
    return [tag.strip() for tag in tags_csv.split(",") if tag.strip()]


def _parse_csv(csv_text: str) -> List[str]:
    if not csv_text:
        return []
    return [item.strip() for item in csv_text.split(",") if item.strip()]


def _slug(value: str, fallback: str = "item") -> str:
    raw = (value or "").strip().lower()
    cleaned = re.sub(r"[^a-z0-9]+", ".", raw).strip(".")
    return cleaned or fallback


def _parse_json_dict(raw: str, field_name: str) -> Dict[str, Any]:
    text = (raw or "").strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except Exception as exc:
        raise ValueError(f"{field_name} inválido: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"{field_name} deve ser JSON object")
    return parsed


def _parse_json_list(raw: str, field_name: str) -> List[Any]:
    text = (raw or "").strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except Exception as exc:
        raise ValueError(f"{field_name} inválido: {exc}") from exc
    if not isinstance(parsed, list):
        raise ValueError(f"{field_name} deve ser JSON array")
    return parsed


def _memory_status_from_lifecycle(status: str) -> str:
    normalized = (status or "active").strip().lower()
    if normalized in {"active", "enabled", "ready", "ok"}:
        return "active"
    if normalized in {"pending", "pending_validation", "testing", "test", "draft", "in_review"}:
        return "pending_validation"
    if normalized in {"deprecated", "inactive", "disabled", "archived"}:
        return "deprecated"
    raise ValueError(
        "status inválido: "
        f"{status}. Use: active|pending|pending_validation|deprecated "
        "(aliases aceitos: testing/draft/inactive/etc)."
    )


def _lifecycle_from_memory_status(memory_status: str, content_status: str) -> str:
    if content_status in {"active", "pending", "deprecated"}:
        return content_status
    if memory_status == "pending_validation":
        return "pending"
    return memory_status


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class MemoryToolkit(Toolkit):
    def __init__(self, store: StructuredMemoryStore):
        self.store = store
        tools = [
            self.memory_create,
            self.memory_supersede,
            self.memory_deprecate,
            self.memory_mark_conflicting,
            self.memory_query,
            self.memory_upsert_core_block,
            self.tool_map_register,
            self.tool_map_list,
            self.capability_register,
            self.capability_list,
            self.skill_register,
            self.routine_register,
            self.routine_list,
        ]
        super().__init__(
            name="memory_toolkit",
            tools=tools,
            requires_confirmation_tools=["memory_supersede", "memory_upsert_core_block"],
        )

    def memory_create(
        self,
        layer: str,
        memory_type: str,
        content: str,
        source: str = "tool",
        confidence: float = 0.9,
        tags_csv: str = "",
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Cria memória estruturada versionada com dedup e detecção de conflito.

        Args:
            layer: Camada oficial de memória (identity, jarvis_core, capabilities, etc).
            memory_type: Tipo/subtipo da memória.
            content: Conteúdo textual da memória.
            source: Origem da memória (user|agent|tool|import|system).
            confidence: Confiança [0..1].
            tags_csv: Tags separadas por vírgula.
            idempotency_key: Chave opcional de idempotência para dedup.
        """
        result = self.store.create_memory(
            layer=layer,
            type=memory_type,
            content=content,
            source=source,
            confidence=confidence,
            tags=_parse_tags(tags_csv),
            idempotency_key=idempotency_key,
        )
        return result.model_dump(mode="json")

    def memory_supersede(
        self,
        memory_id: str,
        content: str,
        reason: str,
        confidence: float = 0.95,
        tags_csv: str = "",
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Cria nova versão superseding a memória anterior e deprecia a anterior.

        Esta tool exige confirmação para evitar sobrescrita indevida em fatos críticos.
        """
        result = self.store.supersede_memory(
            memory_id=memory_id,
            content=content,
            reason=reason,
            confidence=confidence,
            tags=_parse_tags(tags_csv),
            idempotency_key=idempotency_key,
        )
        return result.model_dump(mode="json")

    def memory_deprecate(self, memory_id: str, reason: str) -> Dict[str, Any]:
        """Marca memória como deprecated mantendo histórico/versionamento."""
        updated = self.store.deprecate_memory(memory_id=memory_id, reason=reason)
        return {
            "ok": updated is not None,
            "record": updated.model_dump(mode="json") if updated is not None else None,
        }

    def memory_mark_conflicting(self, memory_id: str, reason: str) -> Dict[str, Any]:
        """Marca memória como conflicting para fluxo HITL de resolução."""
        updated = self.store.mark_conflicting(memory_id=memory_id, reason=reason)
        return {
            "ok": updated is not None,
            "record": updated.model_dump(mode="json") if updated is not None else None,
        }

    def memory_query(
        self,
        layer: Optional[str] = None,
        memory_type: Optional[str] = None,
        status: Optional[str] = None,
        tags_csv: str = "",
        limit: int = 20,
    ) -> Dict[str, Any]:
        """Consulta memórias por camada/tipo/status/tags."""
        has_explicit_filter = any(
            [
                bool((layer or "").strip()),
                bool((memory_type or "").strip()),
                bool((status or "").strip()),
                bool(tags_csv.strip()),
            ]
        )
        if not has_explicit_filter:
            return {
                "blocked": True,
                "message": "memory_query requer filtro explícito (layer/memory_type/status/tags_csv).",
                "hint": "Exemplo: layer='identity', memory_type='profile'.",
            }
        rows = self.store.query_memories(
            layer=layer,
            type=memory_type,
            status=status,
            tags=_parse_tags(tags_csv),
            limit=max(1, min(limit, 200)),
        )
        return {
            "count": len(rows),
            "items": [row.model_dump(mode="json") for row in rows],
        }

    def memory_upsert_core_block(self, block_type: str, content: str, reason: str) -> Dict[str, Any]:
        """Atualiza manualmente um core block (human/persona/policies/routing/tool_map_summary)."""
        if block_type not in CORE_BLOCK_TYPES:
            raise ValueError(f"block_type inválido: {block_type}")
        current = self.store.get_latest_active(layer="jarvis_core", memory_type=block_type)
        if current is None:
            created = self.store.create_memory(
                layer="jarvis_core",
                type=block_type,
                content=content,
                source="tool",
                confidence=1.0,
                tags=["core", "manual_update"],
            )
            return {"action": "created", "record": created.record.model_dump(mode="json")}

        superseded = self.store.supersede_memory(
            memory_id=str(current.id),
            content=content,
            reason=reason,
            source="tool",
            confidence=1.0,
            tags=["core", "manual_update"],
        )
        return {"action": "updated", "record": superseded.record.model_dump(mode="json")}

    def tool_map_register(
        self,
        tool_name: str,
        category: str,
        description: str = "",
        input_schema_json: str = "{}",
        output_schema_json: str = "{}",
        risk_level: str = "low",
        required_gate: str = "none",
        executor_scope: str = "any",
        examples_csv: str = "",
        status: str = "active",
        last_validated_at: str = "",
        tags_csv: str = "",
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Registra/atualiza uma entrada no Tool Map versionado."""
        if not (tool_name or "").strip():
            raise ValueError("tool_name é obrigatório")
        content = {
            "tool_name": tool_name.strip(),
            "category": (category or "general").strip(),
            "description": (description or "").strip(),
            "input_schema": _parse_json_dict(input_schema_json, "input_schema_json"),
            "output_schema": _parse_json_dict(output_schema_json, "output_schema_json"),
            "risk_level": (risk_level or "low").strip().lower(),
            "required_gate": (required_gate or "none").strip().lower(),
            "executor_scope": (executor_scope or "any").strip().lower(),
            "examples": _parse_csv(examples_csv),
            "status": _lifecycle_from_memory_status(
                _memory_status_from_lifecycle(status),
                (status or "active").strip().lower(),
            ),
            "last_validated_at": (last_validated_at or "").strip() or None,
        }
        result = self.store.create_memory(
            layer="tool_map",
            type=f"tool.{_slug(tool_name, 'tool')}",
            content=content,
            source="tool",
            confidence=0.95,
            tags=sorted(set(_parse_tags(tags_csv) + ["tool_map", f"category:{content['category']}"])),
            status=_memory_status_from_lifecycle(status),
            idempotency_key=idempotency_key,
        )
        return result.model_dump(mode="json")

    def tool_map_list(self, status: Optional[str] = None, limit: int = 100) -> Dict[str, Any]:
        """Lista Tool Map consultável para resposta de inventário de tools."""
        target_status = _memory_status_from_lifecycle(status) if status else None
        rows = self.store.query_memories(
            layer="tool_map",
            status=target_status,
            limit=max(1, min(limit, 500)),
        )
        items: List[Dict[str, Any]] = []
        for row in rows:
            if not isinstance(row.content, dict):
                continue
            raw_tool_name = str(row.content.get("tool_name", "")).strip()
            row_type = str(row.type).strip()
            if not raw_tool_name and not row_type.startswith("tool."):
                continue
            tool_name = raw_tool_name or row_type[len("tool.") :]
            lifecycle = _lifecycle_from_memory_status(row.status, str(row.content.get("status", "")).strip())
            items.append(
                {
                    "memory_id": str(row.id),
                    "tool_name": tool_name,
                    "category": row.content.get("category", "general"),
                    "risk_level": row.content.get("risk_level", "unknown"),
                    "required_gate": row.content.get("required_gate", "none"),
                    "executor_scope": row.content.get("executor_scope", "any"),
                    "status": lifecycle,
                    "last_validated_at": row.content.get("last_validated_at"),
                    "updated_at": row.updated_at.isoformat(),
                }
            )
        items.sort(key=lambda item: str(item.get("tool_name", "")).lower())
        return {"count": len(items), "items": items}

    def capability_register(
        self,
        capability_id: str,
        description: str = "",
        required_tools_csv: str = "",
        executor_scope: str = "any",
        risk_level: str = "low",
        gate: str = "none",
        status: str = "pending",
        smoke_test_ref: str = "",
        evidence_ref: str = "",
        validated_at: str = "",
        tags_csv: str = "",
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Registra/atualiza capability no registry com status e evidências."""
        if not (capability_id or "").strip():
            raise ValueError("capability_id é obrigatório")
        memory_status = _memory_status_from_lifecycle(status)
        lifecycle = _lifecycle_from_memory_status(memory_status, (status or "").strip().lower())
        smoke_test_ref_value = (smoke_test_ref or "").strip() or None
        evidence_ref_value = (evidence_ref or "").strip() or None
        if lifecycle == "active":
            if not smoke_test_ref_value:
                raise ValueError("status=active exige smoke_test_ref.")
            if not evidence_ref_value:
                raise ValueError("status=active exige evidence_ref.")
        content = {
            "capability_id": capability_id.strip(),
            "description": (description or "").strip(),
            "required_tools": _parse_csv(required_tools_csv),
            "executor_scope": (executor_scope or "any").strip().lower(),
            "risk_level": (risk_level or "low").strip().lower(),
            "gate": (gate or "none").strip().lower(),
            "status": lifecycle,
            "smoke_test_ref": smoke_test_ref_value,
            "evidence_ref": evidence_ref_value,
            "validated_at": (validated_at or "").strip() or (_utc_iso() if lifecycle == "active" else None),
        }
        result = self.store.create_memory(
            layer="capabilities",
            type=f"capability.{_slug(capability_id, 'capability')}",
            content=content,
            source="tool",
            confidence=0.95,
            tags=sorted(set(_parse_tags(tags_csv) + ["capability", f"status:{lifecycle}"])),
            status=memory_status,
            idempotency_key=idempotency_key,
        )
        return result.model_dump(mode="json")

    def capability_list(self, status: Optional[str] = None, limit: int = 200) -> Dict[str, Any]:
        """Lista capabilities ativas/pendentes/deprecated do registry."""
        target_status = _memory_status_from_lifecycle(status) if status else None
        rows = self.store.query_memories(
            layer="capabilities",
            status=target_status,
            limit=max(1, min(limit, 500)),
        )
        items: List[Dict[str, Any]] = []
        for row in rows:
            if not isinstance(row.content, dict):
                continue
            lifecycle = _lifecycle_from_memory_status(row.status, str(row.content.get("status", "")).strip())
            items.append(
                {
                    "memory_id": str(row.id),
                    "capability_id": row.content.get("capability_id", row.type),
                    "description": row.content.get("description"),
                    "required_tools": row.content.get("required_tools", []),
                    "executor_scope": row.content.get("executor_scope", "any"),
                    "risk_level": row.content.get("risk_level", "low"),
                    "gate": row.content.get("gate", "none"),
                    "status": lifecycle,
                    "smoke_test_ref": row.content.get("smoke_test_ref"),
                    "evidence_ref": row.content.get("evidence_ref"),
                    "validated_at": row.content.get("validated_at"),
                    "updated_at": row.updated_at.isoformat(),
                }
            )
        items.sort(key=lambda item: str(item.get("capability_id", "")).lower())
        return {"count": len(items), "items": items}

    def skill_register(
        self,
        skill_id: str,
        goal: str,
        steps_json: str = "[]",
        constraints_json: str = "{}",
        knowledge_refs_csv: str = "",
        examples_csv: str = "",
        status: str = "active",
        tags_csv: str = "",
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Registra/atualiza skill reutilizável referenciando capabilities."""
        if not (skill_id or "").strip():
            raise ValueError("skill_id é obrigatório")
        if not (goal or "").strip():
            raise ValueError("goal é obrigatório")
        content = {
            "skill_id": skill_id.strip(),
            "goal": goal.strip(),
            "steps": _parse_json_list(steps_json, "steps_json"),
            "constraints": _parse_json_dict(constraints_json, "constraints_json"),
            "knowledge_refs": _parse_csv(knowledge_refs_csv),
            "examples": _parse_csv(examples_csv),
            "status": _lifecycle_from_memory_status(
                _memory_status_from_lifecycle(status),
                (status or "active").strip().lower(),
            ),
        }
        result = self.store.create_memory(
            layer="skills",
            type=f"skill.{_slug(skill_id, 'skill')}",
            content=content,
            source="tool",
            confidence=0.9,
            tags=sorted(set(_parse_tags(tags_csv) + ["skill"])),
            status=_memory_status_from_lifecycle(status),
            idempotency_key=idempotency_key,
        )
        return result.model_dump(mode="json")

    def routine_register(
        self,
        routine_id: str,
        skill_ref: str,
        trigger: str = "manual",
        conditions_json: str = "{}",
        schedule: str = "",
        status: str = "active",
        tags_csv: str = "",
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Registra/atualiza routine (skill + trigger)."""
        if not (routine_id or "").strip():
            raise ValueError("routine_id é obrigatório")
        if not (skill_ref or "").strip():
            raise ValueError("skill_ref é obrigatório")
        content = {
            "routine_id": routine_id.strip(),
            "skill_ref": skill_ref.strip(),
            "trigger": (trigger or "manual").strip().lower(),
            "conditions": _parse_json_dict(conditions_json, "conditions_json"),
            "schedule": (schedule or "").strip() or None,
            "status": _lifecycle_from_memory_status(
                _memory_status_from_lifecycle(status),
                (status or "active").strip().lower(),
            ),
            "last_run": None,
            "last_result": None,
        }
        result = self.store.create_memory(
            layer="routines",
            type=f"routine.{_slug(routine_id, 'routine')}",
            content=content,
            source="tool",
            confidence=0.9,
            tags=sorted(set(_parse_tags(tags_csv) + ["routine", f"trigger:{content['trigger']}"])),
            status=_memory_status_from_lifecycle(status),
            idempotency_key=idempotency_key,
        )
        return result.model_dump(mode="json")

    def routine_list(self, status: Optional[str] = None, limit: int = 200) -> Dict[str, Any]:
        """Lista routines para auditoria e debug de triggers."""
        target_status = _memory_status_from_lifecycle(status) if status else None
        rows = self.store.query_memories(
            layer="routines",
            status=target_status,
            limit=max(1, min(limit, 500)),
        )
        items: List[Dict[str, Any]] = []
        for row in rows:
            if not isinstance(row.content, dict):
                continue
            lifecycle = _lifecycle_from_memory_status(row.status, str(row.content.get("status", "")).strip())
            items.append(
                {
                    "memory_id": str(row.id),
                    "routine_id": row.content.get("routine_id", row.type),
                    "skill_ref": row.content.get("skill_ref"),
                    "trigger": row.content.get("trigger"),
                    "conditions": row.content.get("conditions", {}),
                    "schedule": row.content.get("schedule"),
                    "status": lifecycle,
                    "last_run": row.content.get("last_run"),
                    "last_result": row.content.get("last_result"),
                    "updated_at": row.updated_at.isoformat(),
                }
            )
        items.sort(key=lambda item: str(item.get("routine_id", "")).lower())
        return {"count": len(items), "items": items}
