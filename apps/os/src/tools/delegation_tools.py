from __future__ import annotations

import ast
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from agno.tools.toolkit import Toolkit

from src.memory import StructuredMemoryStore

SUPPORTED_AGENTS = {
    "research_agent",
    "code_agent",
    "computer_agent",
    "mobile_agent",
    "designer_agent",
}

AGENT_ALIASES = {
    "file_management_agent": "computer_agent",
    "file_manager_agent": "computer_agent",
    "filesystem_agent": "computer_agent",
    "desktop_agent": "computer_agent",
}


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slug(value: str, fallback: str = "item") -> str:
    raw = (value or "").strip().lower()
    cleaned = re.sub(r"[^a-z0-9]+", "-", raw).strip("-")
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


def _parse_json_dict_safe(raw: str, field_name: str, warnings: List[str]) -> Dict[str, Any]:
    text = (raw or "").strip()
    if not text:
        return {}
    try:
        return _parse_json_dict(text, field_name)
    except Exception as exc:
        try:
            parsed = ast.literal_eval(text)
            if isinstance(parsed, dict):
                warnings.append(f"{field_name} inválido como JSON; aplicado fallback por literal_eval.")
                return parsed
        except Exception:
            pass
        warnings.append(f"{field_name} inválido; usando objeto vazio. detalhe={exc}")
        return {}


def _parse_csv(raw: str) -> List[str]:
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def _as_memory_status(value: str) -> str:
    status = (value or "").strip().lower()
    if status in {"active", "pending_validation", "deprecated", "conflicting"}:
        return status
    if status in {"pending", "testing", "draft"}:
        return "pending_validation"
    if status in {"inactive", "disabled"}:
        return "deprecated"
    return "active"


def _supported_agent(agent_id: str) -> bool:
    return agent_id in SUPPORTED_AGENTS


def _normalize_agent_id(agent_id: str) -> str:
    raw = (agent_id or "").strip()
    if not raw:
        return ""
    return AGENT_ALIASES.get(raw, raw)


class DelegationToolkit(Toolkit):
    def __init__(self, store: StructuredMemoryStore, plans_dir: Path):
        self.store = store
        self.plans_dir = plans_dir
        self.plans_dir.mkdir(parents=True, exist_ok=True)
        super().__init__(name="delegation_toolkit", tools=[self.run_agent_task])

    def _research_task(self, objective: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        domain = str(payload.get("domain", "general")).strip() or "general"
        topic = str(payload.get("topic", objective)).strip() or objective
        suggested_sources = payload.get("sources")
        if not isinstance(suggested_sources, list) or not suggested_sources:
            suggested_sources = [
                {"title": "Documentação oficial do vendor", "url": "https://docs.example.com"},
                {"title": "API reference primária", "url": "https://api.example.com/reference"},
            ]
        tags = sorted(set([f"domain:{domain}", "research", "capability-gap"]))
        ingest_plan = {
            "scope": "domain",
            "domain": domain,
            "source_ref_strategy": "vendor-docs+api-reference",
            "tags": tags,
            "steps": [
                "Validar fontes primárias e versões.",
                "Ingerir documentos no Knowledge com metadata completa.",
                "Executar query de grounding para validar recuperação.",
            ],
        }
        result = {
            "summary": f"Pesquisa inicial preparada para: {topic}",
            "sources": suggested_sources,
            "ingest_plan": ingest_plan,
        }
        evidence = [
            {
                "kind": "research_report",
                "ref": f"research:{_slug(topic, 'topic')}:{int(datetime.now().timestamp())}",
                "generated_at": _utc_iso(),
                "source_count": len(suggested_sources),
            }
        ]
        recommended = [
            {
                "layer": "training",
                "type": f"research.proposal.{_slug(topic, 'topic')}",
                "content": {
                    "objective": objective,
                    "topic": topic,
                    "domain": domain,
                    "sources": suggested_sources,
                    "ingest_plan": ingest_plan,
                    "status": "pending_validation",
                },
                "status": "pending_validation",
                "tags": ["research", "proposal", f"domain:{domain}"],
                "reason": "Research proposal generated by specialist agent.",
            }
        ]
        return {"result": result, "evidence": evidence, "recommended_memory_writes": recommended}

    def _code_task(self, objective: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        scope = str(payload.get("scope", "implementation")).strip() or "implementation"
        title = str(payload.get("title", objective)).strip() or objective
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        filename = f"{stamp}-{_slug(title, 'plan')}.md"
        plan_path = self.plans_dir / filename
        plan_content = "\n".join(
            [
                f"# Plan - {title}",
                "",
                f"- Generated at: {_utc_iso()}",
                f"- Scope: {scope}",
                "",
                "## Objective",
                objective,
                "",
                "## Steps",
                "1. Validate requirements and constraints.",
                "2. Implement changes with minimal blast radius.",
                "3. Execute smoke tests and collect evidence.",
                "4. Update capability/tool map/skills if applicable.",
                "",
                "## Acceptance",
                "- Feature works end-to-end.",
                "- Evidence references are recorded.",
                "- Checklist item can be marked complete.",
            ]
        )
        plan_path.write_text(plan_content, encoding="utf-8")
        result = {
            "plan_file": str(plan_path),
            "summary": "Implementation plan generated.",
        }
        evidence = [
            {
                "kind": "plan_file",
                "ref": str(plan_path),
                "generated_at": _utc_iso(),
            }
        ]
        recommended = [
            {
                "layer": "training",
                "type": f"code.plan.{_slug(title, 'plan')}",
                "content": {
                    "objective": objective,
                    "plan_file": str(plan_path),
                    "status": "active",
                },
                "status": "active",
                "tags": ["code", "plan"],
                "reason": "Implementation plan generated by code_agent.",
            }
        ]
        return {"result": result, "evidence": evidence, "recommended_memory_writes": recommended}

    def _computer_task(self, objective: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        action = str(payload.get("action", "smoke_test")).strip() or "smoke_test"
        capability_id = str(payload.get("capability_id", "")).strip()
        smoke_test_ref = str(payload.get("smoke_test_ref", "")).strip()
        evidence_ref = str(payload.get("evidence_ref", "")).strip() or f"desktop-evidence:{int(datetime.now().timestamp())}"

        result = {
            "executor": "desktop",
            "action": action,
            "status": "completed",
            "summary": f"Desktop specialist executed/simulated action: {action}",
        }
        evidence = [
            {
                "kind": "desktop_execution",
                "ref": evidence_ref,
                "executor": "desktop",
                "action": action,
                "timestamp": _utc_iso(),
            }
        ]
        recommended: List[Dict[str, Any]] = []
        if capability_id:
            recommended.append(
                {
                    "layer": "capabilities",
                    "type": f"capability.{_slug(capability_id, 'capability').replace('-', '.')}",
                    "content": {
                        "capability_id": capability_id,
                        "description": f"Capability activated after desktop smoke: {objective}",
                        "required_tools": _parse_csv(str(payload.get("required_tools_csv", "")).strip()),
                        "executor_scope": str(payload.get("executor_scope", "desktop")).strip() or "desktop",
                        "risk_level": str(payload.get("risk_level", "medium")).strip() or "medium",
                        "gate": str(payload.get("gate", "confirm")).strip() or "confirm",
                        "status": "active",
                        "smoke_test_ref": smoke_test_ref or f"training.smoke.{_slug(capability_id)}",
                        "evidence_ref": evidence_ref,
                        "validated_at": _utc_iso(),
                    },
                    "status": "active",
                    "tags": ["capability", "activation", "desktop"],
                    "reason": "Capability promoted after desktop smoke test.",
                }
            )

        tool_name = str(payload.get("tool_name", "")).strip()
        if tool_name:
            recommended.append(
                {
                    "layer": "tool_map",
                    "type": f"tool.{_slug(tool_name, 'tool').replace('-', '.')}",
                    "content": {
                        "tool_name": tool_name,
                        "category": str(payload.get("tool_category", "executor")).strip() or "executor",
                        "description": str(payload.get("tool_description", f"Tool registrada no fluxo de learning: {tool_name}")).strip(),
                        "input_schema": payload.get("tool_input_schema", {}) if isinstance(payload.get("tool_input_schema"), dict) else {},
                        "output_schema": payload.get("tool_output_schema", {}) if isinstance(payload.get("tool_output_schema"), dict) else {},
                        "risk_level": str(payload.get("risk_level", "medium")).strip() or "medium",
                        "required_gate": str(payload.get("gate", "confirm")).strip() or "confirm",
                        "executor_scope": str(payload.get("executor_scope", "desktop")).strip() or "desktop",
                        "examples": payload.get("tool_examples", []) if isinstance(payload.get("tool_examples"), list) else [],
                        "status": "active",
                        "last_validated_at": _utc_iso(),
                    },
                    "status": "active",
                    "tags": ["tool_map", "learning_loop", "auto_update"],
                    "reason": "Tool map updated by learning loop after smoke.",
                }
            )

        skill_id = str(payload.get("skill_id", "")).strip()
        if skill_id:
            steps = payload.get("skill_steps")
            if not isinstance(steps, list):
                steps = []
                if capability_id:
                    steps.append({"name": "execute_capability", "capability_id": capability_id})
            recommended.append(
                {
                    "layer": "skills",
                    "type": f"skill.{_slug(skill_id, 'skill').replace('-', '.')}",
                    "content": {
                        "skill_id": skill_id,
                        "goal": str(payload.get("skill_goal", objective)).strip() or objective,
                        "steps": steps,
                        "constraints": payload.get("skill_constraints", {}) if isinstance(payload.get("skill_constraints"), dict) else {},
                        "knowledge_refs": payload.get("skill_knowledge_refs", []) if isinstance(payload.get("skill_knowledge_refs"), list) else [],
                        "examples": payload.get("skill_examples", []) if isinstance(payload.get("skill_examples"), list) else [],
                        "status": "active",
                    },
                    "status": "active",
                    "tags": ["skills", "learning_loop", "auto_update"],
                    "reason": "Skill updated/created after validated execution.",
                }
            )
        return {"result": result, "evidence": evidence, "recommended_memory_writes": recommended}

    def _mobile_task(self, objective: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        action = str(payload.get("action", "mobile_stub")).strip() or "mobile_stub"
        result = {
            "executor": "mobile",
            "action": action,
            "status": "pending",
            "summary": "Mobile executor stub: ação registrada para implementação/dispatch posterior.",
        }
        evidence = [
            {
                "kind": "mobile_stub",
                "ref": f"mobile-stub:{_slug(action, 'action')}:{int(datetime.now().timestamp())}",
                "timestamp": _utc_iso(),
            }
        ]
        return {"result": result, "evidence": evidence, "recommended_memory_writes": []}

    def _designer_task(self, objective: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        target = str(payload.get("target", "ui")).strip() or "ui"
        result = {
            "status": "draft",
            "design_brief": {
                "objective": objective,
                "target": target,
                "deliverables": ["layout proposal", "interaction notes", "validation checklist"],
            },
        }
        evidence = [
            {
                "kind": "designer_brief",
                "ref": f"designer-brief:{_slug(target, 'target')}:{int(datetime.now().timestamp())}",
                "timestamp": _utc_iso(),
            }
        ]
        return {"result": result, "evidence": evidence, "recommended_memory_writes": []}

    def _dispatch(self, agent_id: str, objective: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        if agent_id == "research_agent":
            return self._research_task(objective, payload)
        if agent_id == "code_agent":
            return self._code_task(objective, payload)
        if agent_id == "computer_agent":
            return self._computer_task(objective, payload)
        if agent_id == "mobile_agent":
            return self._mobile_task(objective, payload)
        if agent_id == "designer_agent":
            return self._designer_task(objective, payload)
        raise ValueError(f"agent_id não suportado: {agent_id}")

    def _apply_memory_writes(self, writes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        applied: List[Dict[str, Any]] = []
        for item in writes:
            try:
                layer = str(item.get("layer", "")).strip()
                memory_type = str(item.get("type", "")).strip()
                content = item.get("content", {})
                status = _as_memory_status(str(item.get("status", "active")))
                tags = item.get("tags", [])
                if not isinstance(tags, list):
                    tags = []
                reason = str(item.get("reason", "")).strip() or None
                write = self.store.create_memory(
                    layer=layer,
                    type=memory_type,
                    content=content,
                    source="tool",
                    confidence=0.9,
                    tags=[str(tag) for tag in tags if str(tag).strip()],
                    reason=reason,
                    status=status,
                )
                applied.append(
                    {
                        "ok": True,
                        "layer": layer,
                        "type": memory_type,
                        "status": status,
                        "memory_id": str(write.record.id),
                        "action": write.action,
                    }
                )
            except Exception as exc:
                applied.append({"ok": False, "error": str(exc), "item": item})
        return applied

    def run_agent_task(
        self,
        agent_id: str,
        objective: str,
        allowed_tools_csv: str = "",
        output_format_json: str = "{}",
        evidence_required_csv: str = "",
        payload_json: str = "{}",
        auto_apply_memory_writes: bool = False,
    ) -> Dict[str, Any]:
        """Executa tarefa delegada para agente especialista com contrato padronizado.

        Retorna sempre:
        - result
        - evidence[]
        - recommended_memory_writes[]
        """
        parse_warnings: List[str] = []
        target_agent_raw = (agent_id or "").strip()
        target_agent = _normalize_agent_id(target_agent_raw)
        if target_agent_raw and target_agent_raw != target_agent:
            parse_warnings.append(
                f"agent_id alias aplicado: '{target_agent_raw}' -> '{target_agent}'."
            )
        if not _supported_agent(target_agent):
            return {
                "ok": False,
                "error": f"agent_id inválido: {target_agent_raw}",
                "agent_id_received": target_agent_raw,
                "agent_id_normalized": target_agent or None,
                "supported_agents": sorted(SUPPORTED_AGENTS),
                "parse_warnings": parse_warnings,
                "delegated_at": _utc_iso(),
            }

        objective_clean = (objective or "").strip()
        if not objective_clean:
            return {
                "ok": False,
                "error": "objective é obrigatório",
                "agent_id": target_agent,
                "supported_agents": sorted(SUPPORTED_AGENTS),
                "parse_warnings": parse_warnings,
                "delegated_at": _utc_iso(),
            }

        payload = _parse_json_dict_safe(payload_json, "payload_json", parse_warnings)
        output_format = _parse_json_dict_safe(output_format_json, "output_format_json", parse_warnings)
        contract = {
            "objective": objective_clean,
            "allowed_tools": _parse_csv(allowed_tools_csv),
            "output_format": output_format,
            "evidence_required": _parse_csv(evidence_required_csv),
        }

        try:
            dispatched = self._dispatch(target_agent, objective_clean, payload)
        except Exception as exc:
            return {
                "ok": False,
                "error": f"dispatch_failed: {exc}",
                "agent_id": target_agent,
                "contract": contract,
                "parse_warnings": parse_warnings,
                "delegated_at": _utc_iso(),
            }
        result = dispatched.get("result", {})
        evidence = dispatched.get("evidence", [])
        recommended_memory_writes = dispatched.get("recommended_memory_writes", [])
        applied_memory_writes = self._apply_memory_writes(recommended_memory_writes) if auto_apply_memory_writes else []

        return {
            "ok": True,
            "agent_id": target_agent,
            "contract": contract,
            "result": result,
            "evidence": evidence,
            "recommended_memory_writes": recommended_memory_writes,
            "applied_memory_writes": applied_memory_writes,
            "parse_warnings": parse_warnings,
            "delegated_at": _utc_iso(),
        }
