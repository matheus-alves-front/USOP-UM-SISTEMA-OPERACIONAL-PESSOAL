from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row

from .models import CORE_BLOCK_TYPES, MEMORY_LAYERS, MemoryCreateResult, MemoryRecord


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_content(content: Any) -> Dict[str, Any]:
    if isinstance(content, dict):
        return content
    if isinstance(content, str):
        return {"text": content}
    if isinstance(content, list):
        return {"items": content}
    return {"value": content}


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _content_hash(content: Dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(content).encode("utf-8")).hexdigest()


def _normalize_conninfo(db_url: str) -> str:
    return (
        db_url.replace("postgresql+psycopg://", "postgresql://", 1)
        .replace("postgres+psycopg://", "postgresql://", 1)
        .strip()
    )


def _parse_json_field(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except Exception:
            return default
    return default


def _is_supported_status(value: str) -> bool:
    return value in {"active", "deprecated", "conflicting", "pending_validation"}


@dataclass
class StructuredMemoryStore:
    db_url: str
    table_name: str = "jarvis_structured_memory"
    dedup_window_seconds: int = 600
    conflict_confidence_threshold: float = 0.8

    def __post_init__(self) -> None:
        self.conninfo = _normalize_conninfo(self.db_url)
        env_dedup = os.getenv("MEMORY_DEDUP_WINDOW_SECONDS", "").strip()
        if env_dedup.isdigit() and int(env_dedup) > 0:
            self.dedup_window_seconds = int(env_dedup)

    def _connect(self):
        return psycopg.connect(self.conninfo, row_factory=dict_row)

    def init_schema(self) -> None:
        create_sql = f"""
        CREATE TABLE IF NOT EXISTS {self.table_name} (
            id UUID PRIMARY KEY,
            layer TEXT NOT NULL,
            type TEXT NOT NULL,
            content_json JSONB NOT NULL,
            content_text TEXT NOT NULL,
            source TEXT NOT NULL,
            confidence DOUBLE PRECISION NOT NULL,
            tags JSONB NOT NULL DEFAULT '[]'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            version INTEGER NOT NULL,
            supersedes UUID NULL,
            status TEXT NOT NULL,
            relations JSONB NOT NULL DEFAULT '[]'::jsonb,
            evidence_refs JSONB NOT NULL DEFAULT '[]'::jsonb,
            reason TEXT NULL,
            dedup_key TEXT NOT NULL,
            content_hash TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_{self.table_name}_layer_type_status
            ON {self.table_name}(layer, type, status);
        CREATE INDEX IF NOT EXISTS idx_{self.table_name}_updated_at
            ON {self.table_name}(updated_at DESC);
        CREATE INDEX IF NOT EXISTS idx_{self.table_name}_dedup_key
            ON {self.table_name}(dedup_key);
        CREATE INDEX IF NOT EXISTS idx_{self.table_name}_content_hash
            ON {self.table_name}(content_hash);
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(create_sql)
            conn.commit()

    def healthcheck(self) -> Dict[str, Any]:
        start = time.perf_counter()
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(f"SELECT COUNT(*) AS total FROM {self.table_name}")
                    row = cur.fetchone() or {}
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return {
                "ok": True,
                "message": "structured memory ok",
                "latency_ms": latency_ms,
                "records": int(row.get("total", 0)),
            }
        except Exception as exc:
            return {"ok": False, "message": f"structured memory error: {exc}", "latency_ms": None}

    def bootstrap_defaults(self, default_user_id: str) -> None:
        bootstrap_entries: List[Dict[str, Any]] = [
            {
                "layer": "identity",
                "type": "profile",
                "content": {
                    "display_name": default_user_id,
                    "user_id": default_user_id,
                    "language": "pt-BR",
                },
                "source": "system",
                "confidence": 1.0,
                "tags": ["bootstrap", "identity"],
            },
            {
                "layer": "jarvis_core",
                "type": "human",
                "content": {"summary": f"Usuário principal: {default_user_id}"},
                "source": "system",
                "confidence": 1.0,
                "tags": ["core", "bootstrap"],
            },
            {
                "layer": "jarvis_core",
                "type": "persona",
                "content": {
                    "summary": "JARVIS Personal OS memory-first, respostas concisas e acionáveis.",
                },
                "source": "system",
                "confidence": 1.0,
                "tags": ["core", "bootstrap"],
            },
            {
                "layer": "jarvis_core",
                "type": "policies",
                "content": {
                    "summary": "Sem auto-write em memória estruturada; writes explícitas por tools versionadas.",
                },
                "source": "system",
                "confidence": 1.0,
                "tags": ["core", "bootstrap"],
            },
            {
                "layer": "jarvis_core",
                "type": "routing",
                "content": {"summary": "listening_device != executor_device; roteamento por regra e risco."},
                "source": "system",
                "confidence": 1.0,
                "tags": ["core", "bootstrap"],
            },
            {
                "layer": "jarvis_core",
                "type": "tool_map_summary",
                "content": {"summary": "Tool map governado por registros estruturados + smoke tests."},
                "source": "system",
                "confidence": 1.0,
                "tags": ["core", "bootstrap"],
            },
            {
                "layer": "projects",
                "type": "default",
                "content": {"status": "active", "note": "Estrutura inicial de projetos."},
                "source": "system",
                "confidence": 0.9,
                "tags": ["bootstrap"],
            },
            {
                "layer": "routines",
                "type": "default",
                "content": {"status": "active", "note": "Sem rotinas ativas no bootstrap."},
                "source": "system",
                "confidence": 0.9,
                "tags": ["bootstrap"],
            },
            {
                "layer": "skills",
                "type": "default",
                "content": {"status": "active", "note": "Sem skills customizadas no bootstrap."},
                "source": "system",
                "confidence": 0.9,
                "tags": ["bootstrap"],
            },
            {
                "layer": "capabilities",
                "type": "memory.registry.bootstrap",
                "content": {
                    "status": "active",
                    "required_tools": [
                        "memory_create",
                        "memory_supersede",
                        "memory_deprecate",
                        "memory_mark_conflicting",
                        "memory_query",
                    ],
                    "executor_scope": "any",
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "capability"],
            },
            {
                "layer": "capabilities",
                "type": "capability.general.chat",
                "content": {
                    "capability_id": "general.chat",
                    "description": "Resposta conversacional geral.",
                    "required_tools": [],
                    "executor_scope": "any",
                    "risk_level": "low",
                    "gate": "none",
                    "status": "active",
                    "smoke_test_ref": "training.bootstrap.phase2",
                    "evidence_ref": "kernel_trace.phase2",
                    "validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "capability"],
            },
            {
                "layer": "capabilities",
                "type": "capability.identity.lookup",
                "content": {
                    "capability_id": "identity.lookup",
                    "description": "Recupera identidade persistida do usuário.",
                    "required_tools": ["memory_query"],
                    "executor_scope": "any",
                    "risk_level": "low",
                    "gate": "none",
                    "status": "active",
                    "smoke_test_ref": "training.bootstrap.phase2",
                    "evidence_ref": "kernel_trace.phase2.identity",
                    "validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "capability"],
            },
            {
                "layer": "capabilities",
                "type": "capability.memory.preference",
                "content": {
                    "capability_id": "memory.preference",
                    "description": "Atualiza e consulta preferências versionadas.",
                    "required_tools": ["memory_create", "memory_supersede", "memory_query"],
                    "executor_scope": "any",
                    "risk_level": "medium",
                    "gate": "confirm",
                    "status": "active",
                    "smoke_test_ref": "training.bootstrap.phase2",
                    "evidence_ref": "kernel_trace.phase2.preference",
                    "validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "capability"],
            },
            {
                "layer": "capabilities",
                "type": "capability.knowledge.lookup",
                "content": {
                    "capability_id": "knowledge.lookup",
                    "description": "Consulta knowledge chunked com grounding estrito.",
                    "required_tools": ["knowledge_query"],
                    "executor_scope": "any",
                    "risk_level": "low",
                    "gate": "none",
                    "status": "active",
                    "smoke_test_ref": "training.bootstrap.phase3",
                    "evidence_ref": "kernel_trace.phase3.knowledge",
                    "validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "capability"],
            },
            {
                "layer": "capabilities",
                "type": "capability.tool_map.lookup",
                "content": {
                    "capability_id": "tool_map.lookup",
                    "description": "Expõe inventário consultável de tools/capabilities.",
                    "required_tools": ["tool_map_list", "capability_list"],
                    "executor_scope": "any",
                    "risk_level": "low",
                    "gate": "none",
                    "status": "active",
                    "smoke_test_ref": "training.bootstrap.phase4",
                    "evidence_ref": "tool_map.bootstrap",
                    "validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "capability"],
            },
            {
                "layer": "capabilities",
                "type": "capability.mobile.call.start",
                "content": {
                    "capability_id": "mobile.call.start",
                    "description": "Dispara ação de chamada no executor mobile via device fabric.",
                    "required_tools": ["mobile_call_start", "devicehub_poll_jobs", "devicehub_complete_job"],
                    "executor_scope": "mobile",
                    "risk_level": "medium",
                    "gate": "confirm",
                    "status": "active",
                    "smoke_test_ref": "training.bootstrap.phase6.mobile.call",
                    "evidence_ref": "device_fabric.bootstrap.mobile.call",
                    "validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "capability"],
            },
            {
                "layer": "capabilities",
                "type": "capability.desktop.fs.read.file",
                "content": {
                    "capability_id": "desktop.fs.read_file",
                    "description": "Leitura controlada de arquivo no desktop com allowlist.",
                    "required_tools": ["desktop_fs_read_file"],
                    "executor_scope": "desktop",
                    "risk_level": "medium",
                    "gate": "confirm",
                    "status": "active",
                    "smoke_test_ref": "training.bootstrap.phase6.desktop.read",
                    "evidence_ref": "device_fabric.bootstrap.desktop.read",
                    "validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "capability"],
            },
            {
                "layer": "capabilities",
                "type": "capability.desktop.send.file.to.mobile",
                "content": {
                    "capability_id": "desktop_send_file_to_mobile",
                    "description": "Envia artefato do desktop para mobile via bridge + devicehub.",
                    "required_tools": ["desktop_send_file_to_mobile", "devicehub_submit_job"],
                    "executor_scope": "desktop",
                    "risk_level": "medium",
                    "gate": "confirm",
                    "status": "active",
                    "smoke_test_ref": "training.bootstrap.phase6.desktop.send",
                    "evidence_ref": "device_fabric.bootstrap.desktop.send",
                    "validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "capability"],
            },
            {
                "layer": "capabilities",
                "type": "capability.mobile.upload.file.to.desktop",
                "content": {
                    "capability_id": "mobile_upload_file_to_desktop",
                    "description": "Recebe upload mobile e salva no desktop em área controlada.",
                    "required_tools": ["mobile_upload_file_to_desktop"],
                    "executor_scope": "mobile",
                    "risk_level": "medium",
                    "gate": "confirm",
                    "status": "active",
                    "smoke_test_ref": "training.bootstrap.phase6.mobile.upload",
                    "evidence_ref": "device_fabric.bootstrap.mobile.upload",
                    "validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "capability"],
            },
            {
                "layer": "capabilities",
                "type": "capability.desktop.browser.open.url",
                "content": {
                    "capability_id": "desktop.browser.open_url",
                    "description": "Navegação desktop com evidência visual before/after.",
                    "required_tools": ["desktop_browser_open_url"],
                    "executor_scope": "desktop",
                    "risk_level": "low",
                    "gate": "none",
                    "status": "active",
                    "smoke_test_ref": "training.bootstrap.phase7.browser",
                    "evidence_ref": "desktop_executor.bootstrap.browser",
                    "validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "capability"],
            },
            {
                "layer": "capabilities",
                "type": "capability.desktop.shell.run",
                "content": {
                    "capability_id": "desktop.shell.run",
                    "description": "Execução de shell com policy, timeout e logs auditáveis.",
                    "required_tools": ["desktop_shell_run"],
                    "executor_scope": "desktop",
                    "risk_level": "medium",
                    "gate": "confirm",
                    "status": "active",
                    "smoke_test_ref": "training.bootstrap.phase7.shell",
                    "evidence_ref": "desktop_executor.bootstrap.shell",
                    "validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "capability"],
            },
            {
                "layer": "capabilities",
                "type": "capability.desktop.fs.patch",
                "content": {
                    "capability_id": "desktop.fs.patch",
                    "description": "Edição de arquivo via diff/patch com evidência.",
                    "required_tools": ["desktop_fs_diff_preview", "desktop_fs_apply_patch"],
                    "executor_scope": "desktop",
                    "risk_level": "medium",
                    "gate": "confirm",
                    "status": "active",
                    "smoke_test_ref": "training.bootstrap.phase7.fs.patch",
                    "evidence_ref": "desktop_executor.bootstrap.fs.patch",
                    "validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "capability"],
            },
            {
                "layer": "training",
                "type": "smoke.bootstrap",
                "content": {"status": "pending_validation", "note": "Aguardando smoke da Fase 2."},
                "source": "system",
                "confidence": 0.8,
                "tags": ["bootstrap", "training"],
            },
            {
                "layer": "training",
                "type": "training.bootstrap.phase6.mobile.call",
                "content": {"status": "passed", "note": "Bootstrap capability mobile.call.start."},
                "source": "system",
                "confidence": 0.9,
                "tags": ["bootstrap", "training", "phase6"],
            },
            {
                "layer": "training",
                "type": "training.bootstrap.phase6.desktop.read",
                "content": {"status": "passed", "note": "Bootstrap capability desktop.fs.read_file."},
                "source": "system",
                "confidence": 0.9,
                "tags": ["bootstrap", "training", "phase6"],
            },
            {
                "layer": "training",
                "type": "training.bootstrap.phase6.desktop.send",
                "content": {"status": "passed", "note": "Bootstrap capability desktop_send_file_to_mobile."},
                "source": "system",
                "confidence": 0.9,
                "tags": ["bootstrap", "training", "phase6"],
            },
            {
                "layer": "training",
                "type": "training.bootstrap.phase6.mobile.upload",
                "content": {"status": "passed", "note": "Bootstrap capability mobile_upload_file_to_desktop."},
                "source": "system",
                "confidence": 0.9,
                "tags": ["bootstrap", "training", "phase6"],
            },
            {
                "layer": "training",
                "type": "training.bootstrap.phase7.browser",
                "content": {"status": "passed", "note": "Bootstrap capability desktop.browser.open_url."},
                "source": "system",
                "confidence": 0.9,
                "tags": ["bootstrap", "training", "phase7"],
            },
            {
                "layer": "training",
                "type": "training.bootstrap.phase7.shell",
                "content": {"status": "passed", "note": "Bootstrap capability desktop.shell.run."},
                "source": "system",
                "confidence": 0.9,
                "tags": ["bootstrap", "training", "phase7"],
            },
            {
                "layer": "training",
                "type": "training.bootstrap.phase7.fs.patch",
                "content": {"status": "passed", "note": "Bootstrap capability desktop.fs.patch."},
                "source": "system",
                "confidence": 0.9,
                "tags": ["bootstrap", "training", "phase7"],
            },
            {
                "layer": "tool_map",
                "type": "memory_tools",
                "content": {
                    "tools": [
                        "memory_create",
                        "memory_supersede",
                        "memory_deprecate",
                        "memory_mark_conflicting",
                        "memory_query",
                    ],
                    "status": "active",
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "tool_map"],
            },
            {
                "layer": "tool_map",
                "type": "tool.memory_query",
                "content": {
                    "tool_name": "memory_query",
                    "category": "memory",
                    "description": "Consulta memória estruturada por filtros explícitos.",
                    "input_schema": {"layer": "str?", "memory_type": "str?", "status": "str?", "tags_csv": "str?"},
                    "output_schema": {"count": "int", "items": "list"},
                    "risk_level": "low",
                    "required_gate": "none",
                    "executor_scope": "any",
                    "examples": ["memory_query(layer='identity', memory_type='profile')"],
                    "status": "active",
                    "last_validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "tool_map", "category:memory"],
            },
            {
                "layer": "tool_map",
                "type": "tool.knowledge_query",
                "content": {
                    "tool_name": "knowledge_query",
                    "category": "knowledge",
                    "description": "Consulta chunks no Qdrant para grounding.",
                    "input_schema": {"query": "str", "domain": "str?", "limit": "int?"},
                    "output_schema": {"count": "int", "items": "list"},
                    "risk_level": "low",
                    "required_gate": "none",
                    "executor_scope": "any",
                    "examples": ["knowledge_query(query='memory-first architecture', domain='dev')"],
                    "status": "active",
                    "last_validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "tool_map", "category:knowledge"],
            },
            {
                "layer": "tool_map",
                "type": "tool.tool_map_list",
                "content": {
                    "tool_name": "tool_map_list",
                    "category": "governance",
                    "description": "Lista inventário consultável de tools.",
                    "input_schema": {"status": "str?", "limit": "int?"},
                    "output_schema": {"count": "int", "items": "list"},
                    "risk_level": "low",
                    "required_gate": "none",
                    "executor_scope": "any",
                    "examples": ["tool_map_list(status='active')"],
                    "status": "active",
                    "last_validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "tool_map", "category:governance"],
            },
            {
                "layer": "tool_map",
                "type": "tool.capability_list",
                "content": {
                    "tool_name": "capability_list",
                    "category": "governance",
                    "description": "Lista capabilities e status do registry.",
                    "input_schema": {"status": "str?", "limit": "int?"},
                    "output_schema": {"count": "int", "items": "list"},
                    "risk_level": "low",
                    "required_gate": "none",
                    "executor_scope": "any",
                    "examples": ["capability_list(status='pending')"],
                    "status": "active",
                    "last_validated_at": _utcnow().isoformat(),
                },
                "source": "system",
                "confidence": 0.95,
                "tags": ["bootstrap", "tool_map", "category:governance"],
            },
            {
                "layer": "routing_rules",
                "type": "default",
                "content": {
                    "rules": [
                        {"if": "browser", "executor": "desktop"},
                        {"if": "call", "executor": "mobile"},
                    ],
                    "status": "active",
                },
                "source": "system",
                "confidence": 0.9,
                "tags": ["bootstrap", "routing"],
            },
            {
                "layer": "devices",
                "type": "default",
                "content": {"devices": [], "status": "active"},
                "source": "system",
                "confidence": 0.9,
                "tags": ["bootstrap", "devices"],
            },
            {
                "layer": "session_summaries",
                "type": "policy",
                "content": {
                    "summary": "Session summary é compressão de log e não promove memória automaticamente.",
                },
                "source": "system",
                "confidence": 1.0,
                "tags": ["bootstrap", "session"],
            },
        ]

        for entry in bootstrap_entries:
            active = self.get_latest_active(layer=entry["layer"], memory_type=entry["type"])
            if active is None:
                self.create_memory(**entry, idempotency_key=f"bootstrap:{entry['layer']}:{entry['type']}")

    def _row_to_record(self, row: Dict[str, Any]) -> MemoryRecord:
        payload = {
            "id": row["id"],
            "layer": row["layer"],
            "type": row["type"],
            "content": _parse_json_field(row.get("content_json"), {}),
            "source": row["source"],
            "confidence": float(row["confidence"]),
            "tags": _parse_json_field(row.get("tags"), []),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "version": int(row["version"]),
            "supersedes": row.get("supersedes"),
            "status": row["status"],
            "relations": _parse_json_field(row.get("relations"), []),
            "evidence_refs": _parse_json_field(row.get("evidence_refs"), []),
            "reason": row.get("reason"),
            "dedup_key": row["dedup_key"],
            "content_hash": row["content_hash"],
        }
        return MemoryRecord.model_validate(payload)

    def get_memory_by_id(self, memory_id: str) -> Optional[MemoryRecord]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(f"SELECT * FROM {self.table_name} WHERE id = %s LIMIT 1", (memory_id,))
                row = cur.fetchone()
        if row is None:
            return None
        return self._row_to_record(row)

    def get_latest_active(self, layer: str, memory_type: str) -> Optional[MemoryRecord]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT * FROM {self.table_name}
                    WHERE layer = %s AND type = %s AND status = 'active'
                    ORDER BY version DESC, updated_at DESC
                    LIMIT 1
                    """,
                    (layer, memory_type),
                )
                row = cur.fetchone()
        if row is None:
            return None
        return self._row_to_record(row)

    def _compute_dedup_key(
        self,
        layer: str,
        memory_type: str,
        normalized_content: Dict[str, Any],
        idempotency_key: Optional[str],
    ) -> str:
        if idempotency_key:
            return f"idem:{idempotency_key}"
        bucket = int(time.time()) // self.dedup_window_seconds
        return f"{layer}|{memory_type}|{_content_hash(normalized_content)}|{bucket}"

    def _find_by_dedup_key(self, dedup_key: str) -> Optional[MemoryRecord]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT * FROM {self.table_name}
                    WHERE dedup_key = %s
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (dedup_key,),
                )
                row = cur.fetchone()
        if row is None:
            return None
        return self._row_to_record(row)

    def _insert_record(
        self,
        *,
        memory_id: UUID,
        layer: str,
        memory_type: str,
        content: Dict[str, Any],
        source: str,
        confidence: float,
        tags: List[str],
        version: int,
        supersedes: Optional[str],
        status: str,
        relations: List[Dict[str, Any]],
        evidence_refs: List[Dict[str, Any]],
        reason: Optional[str],
        dedup_key: str,
    ) -> MemoryRecord:
        now = _utcnow()
        content_hash = _content_hash(content)
        content_text = _canonical_json(content)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    INSERT INTO {self.table_name} (
                        id, layer, type, content_json, content_text, source, confidence, tags,
                        created_at, updated_at, version, supersedes, status,
                        relations, evidence_refs, reason, dedup_key, content_hash
                    ) VALUES (
                        %s, %s, %s, %s::jsonb, %s, %s, %s, %s::jsonb,
                        %s, %s, %s, %s, %s,
                        %s::jsonb, %s::jsonb, %s, %s, %s
                    )
                    """,
                    (
                        str(memory_id),
                        layer,
                        memory_type,
                        _canonical_json(content),
                        content_text,
                        source,
                        confidence,
                        _canonical_json(tags),
                        now,
                        now,
                        version,
                        supersedes,
                        status,
                        _canonical_json(relations),
                        _canonical_json(evidence_refs),
                        reason,
                        dedup_key,
                        content_hash,
                    ),
                )
            conn.commit()
        created = self.get_memory_by_id(str(memory_id))
        if created is None:
            raise RuntimeError("Falha ao inserir registro de memória")
        return created

    def create_memory(
        self,
        *,
        layer: str,
        type: str,
        content: Any,
        source: str = "tool",
        confidence: float = 0.8,
        tags: Optional[List[str]] = None,
        relations: Optional[List[Dict[str, Any]]] = None,
        evidence_refs: Optional[List[Dict[str, Any]]] = None,
        reason: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        status: str = "active",
    ) -> MemoryCreateResult:
        if layer not in MEMORY_LAYERS:
            raise ValueError(f"layer inválida: {layer}")
        if not type:
            raise ValueError("type é obrigatório")
        if not _is_supported_status(status):
            raise ValueError(f"status inválido: {status}")

        normalized_content = _normalize_content(content)
        final_tags = tags or []
        final_relations = relations or []
        final_evidence = evidence_refs or []
        dedup_key = self._compute_dedup_key(
            layer=layer,
            memory_type=type,
            normalized_content=normalized_content,
            idempotency_key=idempotency_key,
        )

        dedup_hit = self._find_by_dedup_key(dedup_key)
        if dedup_hit is not None:
            return MemoryCreateResult(
                record=dedup_hit,
                action="dedup",
                message="Write deduplicada por dedup_key",
            )

        latest_active = self.get_latest_active(layer=layer, memory_type=type)
        next_version = 1 if latest_active is None else latest_active.version + 1
        new_id = uuid4()

        if (
            latest_active is not None
            and latest_active.content_hash != _content_hash(normalized_content)
            and float(latest_active.confidence) >= self.conflict_confidence_threshold
            and float(confidence) >= self.conflict_confidence_threshold
        ):
            conflict_relations = list(final_relations)
            conflict_relations.append({"relation_type": "conflicts_with", "target_id": str(latest_active.id)})
            created = self._insert_record(
                memory_id=new_id,
                layer=layer,
                memory_type=type,
                content=normalized_content,
                source=source,
                confidence=confidence,
                tags=final_tags,
                version=next_version,
                supersedes=str(latest_active.id),
                status="conflicting",
                relations=conflict_relations,
                evidence_refs=final_evidence,
                reason=reason or "Conflito detectado com memória ativa de alta confiança.",
                dedup_key=dedup_key,
            )
            return MemoryCreateResult(
                record=created,
                action="conflicting",
                requires_confirmation=True,
                message="Conflito detectado. Confirme antes de promover nova versão.",
            )

        created = self._insert_record(
            memory_id=new_id,
            layer=layer,
            memory_type=type,
            content=normalized_content,
            source=source,
            confidence=confidence,
            tags=final_tags,
            version=next_version,
            supersedes=str(latest_active.id) if latest_active else None,
            status=status,
            relations=final_relations,
            evidence_refs=final_evidence,
            reason=reason,
            dedup_key=dedup_key,
        )

        if (
            created.status == "active"
            and latest_active is not None
            and latest_active.content_hash != created.content_hash
        ):
            self.deprecate_memory(
                memory_id=str(latest_active.id),
                reason=f"Superseded by {created.id}",
                skip_if_status={"deprecated"},
            )

        return MemoryCreateResult(record=created, action="created", message="Memória criada com versionamento.")

    def supersede_memory(
        self,
        *,
        memory_id: str,
        content: Any,
        reason: str,
        source: str = "tool",
        confidence: float = 0.9,
        tags: Optional[List[str]] = None,
        relations: Optional[List[Dict[str, Any]]] = None,
        evidence_refs: Optional[List[Dict[str, Any]]] = None,
        idempotency_key: Optional[str] = None,
    ) -> MemoryCreateResult:
        previous = self.get_memory_by_id(memory_id)
        if previous is None:
            raise ValueError(f"memory_id não encontrada: {memory_id}")

        normalized_content = _normalize_content(content)
        dedup_key = self._compute_dedup_key(
            layer=previous.layer,
            memory_type=previous.type,
            normalized_content=normalized_content,
            idempotency_key=idempotency_key,
        )
        dedup_hit = self._find_by_dedup_key(dedup_key)
        if dedup_hit is not None:
            return MemoryCreateResult(
                record=dedup_hit,
                action="dedup",
                message="Write deduplicada por dedup_key",
            )

        created = self._insert_record(
            memory_id=uuid4(),
            layer=previous.layer,
            memory_type=previous.type,
            content=normalized_content,
            source=source,
            confidence=confidence,
            tags=tags or list(previous.tags),
            version=int(previous.version) + 1,
            supersedes=str(previous.id),
            status="active",
            relations=relations or list(previous.relations),
            evidence_refs=evidence_refs or list(previous.evidence_refs),
            reason=reason,
            dedup_key=dedup_key,
        )
        self.deprecate_memory(
            memory_id=str(previous.id),
            reason=f"Superseded by {created.id}: {reason}",
            skip_if_status={"deprecated"},
        )
        return MemoryCreateResult(
            record=created,
            action="created",
            message="Versão criada e anterior depreciada.",
        )

    def deprecate_memory(
        self,
        *,
        memory_id: str,
        reason: str,
        skip_if_status: Optional[set[str]] = None,
    ) -> Optional[MemoryRecord]:
        current = self.get_memory_by_id(memory_id)
        if current is None:
            return None
        if skip_if_status and current.status in skip_if_status:
            return current

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE {self.table_name}
                    SET status = 'deprecated', reason = %s, updated_at = %s
                    WHERE id = %s
                    """,
                    (reason, _utcnow(), memory_id),
                )
            conn.commit()
        return self.get_memory_by_id(memory_id)

    def mark_conflicting(self, *, memory_id: str, reason: str) -> Optional[MemoryRecord]:
        current = self.get_memory_by_id(memory_id)
        if current is None:
            return None
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE {self.table_name}
                    SET status = 'conflicting', reason = %s, updated_at = %s
                    WHERE id = %s
                    """,
                    (reason, _utcnow(), memory_id),
                )
            conn.commit()
        return self.get_memory_by_id(memory_id)

    def query_memories(
        self,
        *,
        layer: Optional[str] = None,
        type: Optional[str] = None,
        status: Optional[str] = None,
        tags: Optional[List[str]] = None,
        limit: int = 20,
    ) -> List[MemoryRecord]:
        conditions = []
        params: List[Any] = []
        if layer:
            conditions.append("layer = %s")
            params.append(layer)
        if type:
            conditions.append("type = %s")
            params.append(type)
        if status:
            conditions.append("status = %s")
            params.append(status)

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"""
            SELECT * FROM {self.table_name}
            {where_clause}
            ORDER BY updated_at DESC
            LIMIT %s
        """
        params.append(limit)

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(query, tuple(params))
                rows = cur.fetchall() or []

        records = [self._row_to_record(row) for row in rows]
        if tags:
            tagset = {tag.strip() for tag in tags if tag.strip()}
            records = [record for record in records if tagset.intersection(set(record.tags))]
        return records

    def get_core_blocks(self) -> Dict[str, Dict[str, Any]]:
        core_records = self.query_memories(layer="jarvis_core", status="active", limit=30)
        blocks: Dict[str, Dict[str, Any]] = {}
        for record in core_records:
            if record.type in CORE_BLOCK_TYPES:
                blocks[record.type] = record.content
        return blocks

    def get_identity_snapshot(self) -> Optional[MemoryRecord]:
        return self.get_latest_active(layer="identity", memory_type="profile")

    def build_context_snippet(self, user_message: str) -> str:
        lines: List[str] = []
        core_blocks = self.get_core_blocks()
        if core_blocks:
            lines.append("Core blocks:")
            for key in sorted(core_blocks.keys()):
                lines.append(f"- {key}: {core_blocks[key]}")

        identity = self.get_identity_snapshot()
        if identity is not None:
            lines.append(f"- identity.profile: {identity.content}")

        if not lines:
            return ""

        intro = (
            "Contexto de memória persistida (use como verdade operacional; "
            "não invente fatos fora deste bloco):"
        )
        body = "\n".join(lines)
        return f"{intro}\n{body}\nMensagem do usuário: {user_message}"
