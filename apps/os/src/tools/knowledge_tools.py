from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from agno.tools.toolkit import Toolkit

from src.knowledge import KnowledgeManager
from src.memory import StructuredMemoryStore


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_tags(tags_csv: str) -> List[str]:
    if not tags_csv:
        return []
    return [tag.strip() for tag in tags_csv.split(",") if tag.strip()]


def _normalize_scope(value: str) -> str:
    normalized = (value or "").strip().lower()
    if normalized in {"global", "domain", "agent", "project"}:
        return normalized
    return "global"


def _slug(value: str, fallback: str = "item") -> str:
    raw = (value or "").strip().lower()
    cleaned = re.sub(r"[^a-z0-9]+", "-", raw).strip("-")
    return cleaned or fallback


class KnowledgeToolkit(Toolkit):
    def __init__(self, store: StructuredMemoryStore, manager: KnowledgeManager):
        self.store = store
        self.manager = manager
        tools = [
            self.knowledge_insert_url,
            self.knowledge_insert_file,
            self.knowledge_insert_text,
            self.knowledge_query,
        ]
        super().__init__(name="knowledge_toolkit", tools=tools)

    def _lifecycle_from_capability_record(self, row: Any) -> str:
        content_status = ""
        if isinstance(getattr(row, "content", None), dict):
            content_status = str(row.content.get("status", "")).strip().lower()
        if content_status in {"active", "pending", "deprecated"}:
            return content_status
        memory_status = str(getattr(row, "status", "")).strip().lower()
        if memory_status == "pending_validation":
            return "pending"
        if memory_status == "deprecated":
            return "deprecated"
        return "active"

    def _find_latest_capability_record(self, capability_id: str) -> Optional[Any]:
        target = (capability_id or "").strip()
        if not target:
            return None
        rows = self.store.query_memories(layer="capabilities", status=None, limit=500)
        hits = []
        for row in rows:
            content = row.content if isinstance(row.content, dict) else {}
            row_capability = str(content.get("capability_id", "")).strip()
            if not row_capability:
                row_type = str(getattr(row, "type", "")).strip()
                if row_type.startswith("capability."):
                    row_capability = row_type[len("capability.") :]
            if row_capability == target:
                hits.append(row)
        if not hits:
            return None
        hits.sort(key=lambda item: (item.updated_at, item.version), reverse=True)
        return hits[0]

    def _smoke_ref_exists(self, smoke_test_ref: str) -> bool:
        ref = (smoke_test_ref or "").strip()
        if not ref:
            return False
        if ref.startswith("training.bootstrap."):
            return True
        rows = self.store.query_memories(layer="training", type=ref, status=None, limit=5)
        return bool(rows)

    def _validate_learning_capability(self, capability_id: str) -> Dict[str, Any]:
        target = (capability_id or "").strip()
        if not target:
            return {
                "applicable": False,
                "ok": True,
                "message": "Sem capability vinculada; aprendizado permanece como ingest linked.",
            }
        row = self._find_latest_capability_record(target)
        if row is None:
            return {
                "applicable": True,
                "ok": False,
                "capability_id": target,
                "message": "Capability não encontrada no registry.",
            }
        content = row.content if isinstance(row.content, dict) else {}
        lifecycle = self._lifecycle_from_capability_record(row)
        smoke_test_ref = str(content.get("smoke_test_ref") or "").strip()
        evidence_ref = str(content.get("evidence_ref") or "").strip()
        validated_at = str(content.get("validated_at") or "").strip()
        smoke_found = self._smoke_ref_exists(smoke_test_ref)
        ok = (
            lifecycle == "active"
            and bool(smoke_test_ref)
            and bool(evidence_ref)
            and bool(validated_at)
            and smoke_found
        )
        return {
            "applicable": True,
            "ok": ok,
            "capability_id": target,
            "lifecycle": lifecycle,
            "smoke_test_ref": smoke_test_ref or None,
            "smoke_found": smoke_found,
            "evidence_ref": evidence_ref or None,
            "validated_at": validated_at or None,
            "message": (
                "Capability validada para marcar aprendizado concluído."
                if ok
                else "Capability ainda não está validada com smoke/evidence para concluir aprendizado."
            ),
        }

    def _collect_active_collections(self) -> List[str]:
        collections = set(self.manager.default_collections())
        rows = self.store.query_memories(layer="training", type=None, status="active", limit=500)
        for row in rows:
            if not isinstance(row.content, dict):
                continue
            collection = str(row.content.get("collection", "")).strip()
            if collection:
                collections.add(collection)
        return sorted(collections)

    def _deprecate_previous_ingests(
        self,
        *,
        collection: str,
        source_ref: str,
        domain: str,
        agent_scope: str,
        new_version: int,
        current_memory_id: str,
    ) -> int:
        rows = self.store.query_memories(layer="training", type=None, status="active", limit=500)
        deprecated = 0
        for row in rows:
            if str(row.id) == current_memory_id:
                continue
            content = row.content if isinstance(row.content, dict) else {}
            if str(content.get("ingest_mode", "")).strip() == "":
                continue
            if str(content.get("collection", "")) != collection:
                continue
            if str(content.get("source_ref", "")) != source_ref:
                continue
            if str(content.get("domain", "")) != domain:
                continue
            if str(content.get("agent_scope", "")) != agent_scope:
                continue
            prev_version = int(content.get("doc_version", 1) or 1)
            if prev_version >= new_version:
                continue
            self.store.deprecate_memory(
                memory_id=str(row.id),
                reason=f"Knowledge doc v{prev_version} inativa após ingestão de v{new_version}.",
                skip_if_status={"deprecated"},
            )
            deprecated += 1
        return deprecated

    def _record_ingest_memory(
        self,
        *,
        collection: str,
        source_ref: str,
        domain: str,
        agent_scope: str,
        doc_version: int,
        confidence: float,
        tags: List[str],
        ingest_result: Dict[str, Any],
        idempotency_key: Optional[str],
        learning_validation: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        learning_state = "linked"
        if isinstance(learning_validation, dict) and learning_validation.get("applicable"):
            learning_state = "concluded" if bool(learning_validation.get("ok")) else "pending_validation"
        content = {
            "collection": collection,
            "source_ref": source_ref,
            "domain": domain,
            "agent_scope": agent_scope,
            "doc_version": int(doc_version),
            "is_active": bool((ingest_result.get("metadata") or {}).get("is_active", True)),
            "ingest_mode": ingest_result.get("ingest_mode"),
            "ingested_at": _utc_iso(),
            "learning_status": learning_state,
        }
        if isinstance(learning_validation, dict) and learning_validation.get("applicable"):
            content["required_capability_id"] = learning_validation.get("capability_id")
            content["learning_validation"] = {
                "ok": bool(learning_validation.get("ok")),
                "lifecycle": learning_validation.get("lifecycle"),
                "smoke_test_ref": learning_validation.get("smoke_test_ref"),
                "smoke_found": bool(learning_validation.get("smoke_found", False)),
                "evidence_ref": learning_validation.get("evidence_ref"),
                "validated_at": learning_validation.get("validated_at"),
            }
        relations = [
            {
                "relation_type": "knowledge_collection",
                "target_id": collection,
            }
        ]
        if isinstance(learning_validation, dict) and learning_validation.get("applicable"):
            relations.append(
                {
                    "relation_type": "capability_requirement",
                    "target_id": str(learning_validation.get("capability_id", "")),
                }
            )
        evidence_refs = [
            {
                "kind": "knowledge_ingest",
                "collection": collection,
                "source_ref": source_ref,
                "doc_version": int(doc_version),
                "ingest_mode": ingest_result.get("ingest_mode"),
            }
        ]
        if isinstance(learning_validation, dict) and learning_validation.get("applicable"):
            if learning_validation.get("smoke_test_ref"):
                evidence_refs.append(
                    {
                        "kind": "capability_smoke",
                        "capability_id": str(learning_validation.get("capability_id", "")),
                        "smoke_test_ref": learning_validation.get("smoke_test_ref"),
                    }
                )
            if learning_validation.get("evidence_ref"):
                evidence_refs.append(
                    {
                        "kind": "capability_evidence",
                        "capability_id": str(learning_validation.get("capability_id", "")),
                        "ref": learning_validation.get("evidence_ref"),
                    }
                )

        write = self.store.create_memory(
            layer="training",
            type=f"knowledge_ingest:{_slug(collection)}:{_slug(source_ref)[:64]}",
            content=content,
            source="tool",
            confidence=max(0.0, min(float(confidence), 1.0)),
            tags=sorted(set(tags + ["knowledge", f"collection:{collection}", f"source:{source_ref}"])),
            relations=relations,
            evidence_refs=evidence_refs,
            reason=(
                "Knowledge document ingested and linked to structured memory."
                if learning_state == "linked"
                else (
                    "Knowledge ingest linked to capability but aguardando smoke/evidence para conclusão."
                    if learning_state == "pending_validation"
                    else "Knowledge ingest marcado como aprendizado concluído por capability validada."
                )
            ),
            idempotency_key=idempotency_key,
        )
        deprecated_previous = 0
        if write.action == "created":
            deprecated_previous = self._deprecate_previous_ingests(
                collection=collection,
                source_ref=source_ref,
                domain=domain,
                agent_scope=agent_scope,
                new_version=int(doc_version),
                current_memory_id=str(write.record.id),
            )
        payload = write.model_dump(mode="json")
        payload["deprecated_previous"] = deprecated_previous
        return payload

    def _resolve_collection(self, scope: str, domain: str, agent_scope: str, project_slug: str) -> str:
        return self.manager.collection_name(
            scope=_normalize_scope(scope),
            domain=domain,
            agent_scope=agent_scope,
            project_slug=project_slug,
        )

    def knowledge_insert_url(
        self,
        url: str,
        scope: str = "domain",
        source_ref: str = "",
        domain: str = "general",
        agent_scope: str = "jarvis",
        project_slug: str = "",
        confidence: float = 0.85,
        doc_version: int = 1,
        tags_csv: str = "",
        idempotency_key: Optional[str] = None,
        required_capability_id: str = "",
        mark_as_learned: bool = False,
    ) -> Dict[str, Any]:
        """Ingere URL no Knowledge (Qdrant) e cria write referenciada em structured memory.

        Metadata obrigatório aplicado: source_ref, domain, agent_scope, timestamp,
        confidence, tags, doc_version, is_active.
        """
        collection = self._resolve_collection(scope, domain, agent_scope, project_slug)
        final_source_ref = (source_ref or url or "").strip()
        tags = _parse_tags(tags_csv)
        capability_id = (required_capability_id or "").strip()
        learning_validation = self._validate_learning_capability(capability_id)
        if mark_as_learned and not capability_id:
            return {"ok": False, "message": "mark_as_learned=true exige required_capability_id."}
        if mark_as_learned and not bool(learning_validation.get("ok")):
            return {
                "ok": False,
                "message": "Não é possível marcar aprendizado concluído sem capability ativa + smoke + evidence.",
                "learning_validation": learning_validation,
            }
        result = self.manager.ingest_url(
            collection=collection,
            url=url,
            source_ref=final_source_ref,
            domain=domain,
            agent_scope=agent_scope,
            confidence=confidence,
            tags=tags,
            doc_version=max(1, int(doc_version)),
            is_active=True,
        )
        if not result.get("ok"):
            return result

        memory_write = self._record_ingest_memory(
            collection=collection,
            source_ref=final_source_ref,
            domain=(result.get("metadata") or {}).get("domain", domain),
            agent_scope=(result.get("metadata") or {}).get("agent_scope", agent_scope),
            doc_version=max(1, int(doc_version)),
            confidence=confidence,
            tags=tags,
            ingest_result=result,
            idempotency_key=idempotency_key,
            learning_validation=learning_validation,
        )
        return {
            "ok": True,
            "collection": collection,
            "knowledge": result,
            "memory_write": memory_write,
            "learning_validation": learning_validation,
        }

    def knowledge_insert_file(
        self,
        file_path: str,
        scope: str = "domain",
        source_ref: str = "",
        domain: str = "general",
        agent_scope: str = "jarvis",
        project_slug: str = "",
        confidence: float = 0.85,
        doc_version: int = 1,
        tags_csv: str = "",
        idempotency_key: Optional[str] = None,
        required_capability_id: str = "",
        mark_as_learned: bool = False,
    ) -> Dict[str, Any]:
        """Ingere arquivo local no Knowledge (Qdrant) com chunking configurável."""
        collection = self._resolve_collection(scope, domain, agent_scope, project_slug)
        final_source_ref = (source_ref or file_path or "").strip()
        tags = _parse_tags(tags_csv)
        capability_id = (required_capability_id or "").strip()
        learning_validation = self._validate_learning_capability(capability_id)
        if mark_as_learned and not capability_id:
            return {"ok": False, "message": "mark_as_learned=true exige required_capability_id."}
        if mark_as_learned and not bool(learning_validation.get("ok")):
            return {
                "ok": False,
                "message": "Não é possível marcar aprendizado concluído sem capability ativa + smoke + evidence.",
                "learning_validation": learning_validation,
            }
        result = self.manager.ingest_file(
            collection=collection,
            file_path=file_path,
            source_ref=final_source_ref,
            domain=domain,
            agent_scope=agent_scope,
            confidence=confidence,
            tags=tags,
            doc_version=max(1, int(doc_version)),
            is_active=True,
        )
        if not result.get("ok"):
            return result

        memory_write = self._record_ingest_memory(
            collection=collection,
            source_ref=final_source_ref,
            domain=(result.get("metadata") or {}).get("domain", domain),
            agent_scope=(result.get("metadata") or {}).get("agent_scope", agent_scope),
            doc_version=max(1, int(doc_version)),
            confidence=confidence,
            tags=tags,
            ingest_result=result,
            idempotency_key=idempotency_key,
            learning_validation=learning_validation,
        )
        return {
            "ok": True,
            "collection": collection,
            "knowledge": result,
            "memory_write": memory_write,
            "learning_validation": learning_validation,
        }

    def knowledge_insert_text(
        self,
        text_content: str,
        scope: str = "domain",
        source_ref: str = "",
        domain: str = "general",
        agent_scope: str = "jarvis",
        project_slug: str = "",
        confidence: float = 0.85,
        doc_version: int = 1,
        tags_csv: str = "",
        idempotency_key: Optional[str] = None,
        required_capability_id: str = "",
        mark_as_learned: bool = False,
    ) -> Dict[str, Any]:
        """Ingere texto no Knowledge (Qdrant) e referencia via structured memory."""
        if not (text_content or "").strip():
            return {"ok": False, "message": "text_content é obrigatório."}
        collection = self._resolve_collection(scope, domain, agent_scope, project_slug)
        final_source_ref = (source_ref or "inline_text").strip()
        tags = _parse_tags(tags_csv)
        capability_id = (required_capability_id or "").strip()
        learning_validation = self._validate_learning_capability(capability_id)
        if mark_as_learned and not capability_id:
            return {"ok": False, "message": "mark_as_learned=true exige required_capability_id."}
        if mark_as_learned and not bool(learning_validation.get("ok")):
            return {
                "ok": False,
                "message": "Não é possível marcar aprendizado concluído sem capability ativa + smoke + evidence.",
                "learning_validation": learning_validation,
            }
        result = self.manager.ingest_text(
            collection=collection,
            text_content=text_content,
            source_ref=final_source_ref,
            domain=domain,
            agent_scope=agent_scope,
            confidence=confidence,
            tags=tags,
            doc_version=max(1, int(doc_version)),
            is_active=True,
        )
        if not result.get("ok"):
            return result

        memory_write = self._record_ingest_memory(
            collection=collection,
            source_ref=final_source_ref,
            domain=(result.get("metadata") or {}).get("domain", domain),
            agent_scope=(result.get("metadata") or {}).get("agent_scope", agent_scope),
            doc_version=max(1, int(doc_version)),
            confidence=confidence,
            tags=tags,
            ingest_result=result,
            idempotency_key=idempotency_key,
            learning_validation=learning_validation,
        )
        return {
            "ok": True,
            "collection": collection,
            "knowledge": result,
            "memory_write": memory_write,
            "learning_validation": learning_validation,
        }

    def knowledge_query(
        self,
        query: str,
        domain: str = "",
        agent_scope: str = "",
        limit: int = 5,
        include_inactive: bool = False,
    ) -> Dict[str, Any]:
        """Consulta chunks de Knowledge para grounding estrito."""
        if not (query or "").strip():
            return {"ok": False, "message": "query é obrigatória."}
        collections = self._collect_active_collections()
        hits = self.manager.search(
            query=query,
            collections=collections,
            limit=max(1, min(int(limit), 20)),
            domain=domain,
            agent_scope=agent_scope,
            include_inactive=include_inactive,
        )
        if not hits:
            return {
                "ok": True,
                "count": 0,
                "collections": collections,
                "message": "Sem chunks suficientes. Sugira ingestão (URL/arquivo/texto) antes de afirmar fatos.",
            }
        return {
            "ok": True,
            "count": len(hits),
            "collections": collections,
            "items": hits,
        }
