from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import requests
except Exception:  # pragma: no cover
    requests = None


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slug(value: str, fallback: str = "default") -> str:
    raw = (value or "").strip().lower()
    cleaned = re.sub(r"[^a-z0-9]+", "-", raw).strip("-")
    return cleaned or fallback


def _as_positive_int(raw: str, default: int, *, minimum: int = 1) -> int:
    try:
        value = int((raw or "").strip())
        if value >= minimum:
            return value
    except Exception:
        pass
    return default


def _expand_short_text_for_ingest(text: str, *, minimum_chars: int = 240, max_repeats: int = 6) -> str:
    base = (text or "").strip()
    if len(base) >= minimum_chars:
        return base
    if not base:
        return base
    parts = [base]
    while len("\n\n".join(parts)) < minimum_chars and len(parts) < max_repeats:
        parts.append(base)
    return "\n\n".join(parts)


@dataclass
class KnowledgeManager:
    qdrant_url: str
    qdrant_api_key: Optional[str] = None
    default_agent: str = "jarvis"
    chunk_size: int = 1200
    chunk_overlap: int = 120
    max_results: int = 5
    enabled: bool = field(init=False, default=False)
    disabled_reason: Optional[str] = field(init=False, default=None)
    _knowledge_cache: Dict[str, Any] = field(init=False, default_factory=dict)
    _qdrant_cls: Any = field(init=False, default=None)
    _knowledge_cls: Any = field(init=False, default=None)
    _embedder: Any = field(init=False, default=None)

    def __post_init__(self) -> None:
        self.qdrant_url = (self.qdrant_url or "").strip()
        self.qdrant_api_key = (self.qdrant_api_key or "").strip() or None
        self.chunk_size = max(200, int(self.chunk_size))
        self.chunk_overlap = max(0, min(int(self.chunk_overlap), self.chunk_size - 1))
        self.max_results = max(1, int(self.max_results))

        if not self.qdrant_url:
            self.enabled = False
            self.disabled_reason = "QDRANT_URL não configurada."
            return

        try:
            from agno.knowledge.knowledge import Knowledge
            from agno.vectordb.qdrant import Qdrant
        except Exception as exc:
            self.enabled = False
            self.disabled_reason = (
                "Knowledge desabilitado: dependências ausentes "
                f"(erro: {exc}). Instale `qdrant-client` e `beautifulsoup4`."
            )
            return

        self._knowledge_cls = Knowledge
        self._qdrant_cls = Qdrant
        self._embedder = self._build_embedder()
        self.enabled = True
        self.disabled_reason = None

    def _build_embedder(self) -> Any:
        provider = (os.getenv("LLM_PROVIDER", "ollama") or "ollama").strip().lower()

        if provider == "ollama":
            try:
                from agno.knowledge.embedder.ollama import OllamaEmbedder

                model_id = (os.getenv("OLLAMA_EMBEDDING_MODEL", "nomic-embed-text") or "nomic-embed-text").strip()
                host = (os.getenv("OLLAMA_HOST", "http://localhost:11434") or "").strip() or None
                dimensions = _as_positive_int(
                    os.getenv("OLLAMA_EMBEDDING_DIMENSIONS", "768"),
                    default=768,
                    minimum=64,
                )
                return OllamaEmbedder(id=model_id, host=host, dimensions=dimensions)
            except Exception:
                return None

        if provider == "openai":
            try:
                from agno.knowledge.embedder.openai import OpenAIEmbedder

                model_id = (os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small") or "").strip()
                dimensions = _as_positive_int(
                    os.getenv("OPENAI_EMBEDDING_DIMENSIONS", "1536"),
                    default=1536,
                    minimum=64,
                )
                if model_id:
                    return OpenAIEmbedder(id=model_id, dimensions=dimensions)
                return OpenAIEmbedder(dimensions=dimensions)
            except Exception:
                return None

        return None

    def collection_name(
        self,
        *,
        scope: str,
        domain: str = "",
        agent_scope: str = "",
        project_slug: str = "",
    ) -> str:
        scope_slug = _slug(scope, "global")
        if scope_slug == "global":
            return "jarvis_global"
        if scope_slug == "domain":
            return f"jarvis_domain_{_slug(domain, 'general')}"
        if scope_slug == "agent":
            return f"jarvis_agent_{_slug(agent_scope or self.default_agent, self.default_agent)}"
        if scope_slug == "project":
            return f"jarvis_project_{_slug(project_slug, 'default')}"
        return "jarvis_global"

    def default_collections(self) -> List[str]:
        return [
            "jarvis_global",
            f"jarvis_agent_{_slug(self.default_agent, 'jarvis')}",
        ]

    def _build_knowledge(self, collection: str) -> Any:
        if collection in self._knowledge_cache:
            return self._knowledge_cache[collection]

        if not self.enabled or self._knowledge_cls is None or self._qdrant_cls is None:
            raise RuntimeError(self.disabled_reason or "Knowledge desabilitado.")

        vector_kwargs: Dict[str, Any] = {
            "collection": collection,
            "url": self.qdrant_url,
            "api_key": self.qdrant_api_key,
        }
        if self._embedder is not None:
            vector_kwargs["embedder"] = self._embedder

        vector_db = self._qdrant_cls(**vector_kwargs)
        knowledge = self._knowledge_cls(vector_db=vector_db, max_results=self.max_results)
        self._knowledge_cache[collection] = knowledge
        return knowledge

    def get_knowledge(self, collection: str) -> Any:
        try:
            return self._build_knowledge(collection)
        except Exception:
            return None

    def _build_metadata(
        self,
        *,
        source_ref: str,
        domain: str,
        agent_scope: str,
        confidence: float,
        tags: List[str],
        doc_version: int,
        is_active: bool,
        timestamp: Optional[str] = None,
    ) -> Dict[str, Any]:
        return {
            "source_ref": source_ref,
            "domain": _slug(domain, "general"),
            "agent_scope": _slug(agent_scope or self.default_agent, self.default_agent),
            "timestamp": timestamp or _utc_iso(),
            "confidence": max(0.0, min(float(confidence), 1.0)),
            "tags": tags,
            "doc_version": max(1, int(doc_version)),
            "is_active": bool(is_active),
        }

    def _deactivate_previous_versions(
        self,
        *,
        collection: str,
        source_ref: str,
        domain: str,
        agent_scope: str,
        keep_doc_version: int,
    ) -> int:
        if not self.enabled:
            return 0

        knowledge = self._build_knowledge(collection)
        vector_db = getattr(knowledge, "vector_db", None)
        client = getattr(vector_db, "client", None)
        if client is None:
            return 0

        try:
            from qdrant_client.http import models
        except Exception:
            return 0

        filter_condition = models.Filter(
            must=[
                models.FieldCondition(key="meta_data.source_ref", match=models.MatchValue(value=source_ref)),
                models.FieldCondition(key="meta_data.domain", match=models.MatchValue(value=domain)),
                models.FieldCondition(key="meta_data.agent_scope", match=models.MatchValue(value=agent_scope)),
                models.FieldCondition(key="meta_data.is_active", match=models.MatchValue(value=True)),
            ]
        )

        updated_points = 0
        offset = None
        while True:
            points, next_offset = client.scroll(
                collection_name=collection,
                scroll_filter=filter_condition,
                limit=128,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            if not points:
                break

            for point in points:
                payload = dict(point.payload or {})
                meta_data = dict(payload.get("meta_data") or {})
                doc_version = _as_positive_int(str(meta_data.get("doc_version", "1")), default=1, minimum=1)
                if doc_version == keep_doc_version:
                    continue
                if not bool(meta_data.get("is_active", False)):
                    continue
                meta_data["is_active"] = False
                payload["meta_data"] = meta_data
                client.set_payload(collection_name=collection, payload=payload, points=[point.id])
                updated_points += 1

            if next_offset is None:
                break
            offset = next_offset

        return updated_points

    def _count_points_for_doc(
        self,
        *,
        collection: str,
        source_ref: str,
        domain: str,
        agent_scope: str,
        doc_version: int,
        is_active: Optional[bool] = None,
    ) -> int:
        if not self.enabled:
            return 0

        knowledge = self._build_knowledge(collection)
        vector_db = getattr(knowledge, "vector_db", None)
        client = getattr(vector_db, "client", None)
        if client is None:
            return 0

        try:
            from qdrant_client.http import models
        except Exception:
            return 0

        must = [
            models.FieldCondition(key="meta_data.source_ref", match=models.MatchValue(value=source_ref)),
            models.FieldCondition(key="meta_data.domain", match=models.MatchValue(value=domain)),
            models.FieldCondition(key="meta_data.agent_scope", match=models.MatchValue(value=agent_scope)),
            models.FieldCondition(key="meta_data.doc_version", match=models.MatchValue(value=int(doc_version))),
        ]
        if is_active is not None:
            must.append(models.FieldCondition(key="meta_data.is_active", match=models.MatchValue(value=is_active)))

        count_result = client.count(collection_name=collection, count_filter=models.Filter(must=must), exact=True)
        return int(getattr(count_result, "count", 0) or 0)

    def ingest_text(
        self,
        *,
        collection: str,
        text_content: str,
        source_ref: str,
        domain: str,
        agent_scope: str,
        confidence: float,
        tags: List[str],
        doc_version: int,
        is_active: bool = True,
    ) -> Dict[str, Any]:
        if not self.enabled:
            return {"ok": False, "message": self.disabled_reason or "Knowledge desabilitado."}

        metadata = self._build_metadata(
            source_ref=source_ref,
            domain=domain,
            agent_scope=agent_scope,
            confidence=confidence,
            tags=tags,
            doc_version=doc_version,
            is_active=is_active,
        )

        deactivated_points = 0
        if int(doc_version) > 1:
            deactivated_points = self._deactivate_previous_versions(
                collection=collection,
                source_ref=metadata["source_ref"],
                domain=metadata["domain"],
                agent_scope=metadata["agent_scope"],
                keep_doc_version=int(doc_version),
            )

        before = self._count_points_for_doc(
            collection=collection,
            source_ref=metadata["source_ref"],
            domain=metadata["domain"],
            agent_scope=metadata["agent_scope"],
            doc_version=int(metadata["doc_version"]),
            is_active=True,
        )

        try:
            from agno.knowledge.chunking.fixed import FixedSizeChunking
            from agno.knowledge.reader.text_reader import TextReader

            reader = TextReader(chunking_strategy=FixedSizeChunking(self.chunk_size, self.chunk_overlap))
            knowledge = self._build_knowledge(collection)
            used_file_fallback = False
            ingest_text = _expand_short_text_for_ingest(text_content)
            knowledge.insert(
                name=Path(source_ref).name[:120] or "text",
                text_content=ingest_text,
                metadata=metadata,
                reader=reader,
                upsert=True,
                skip_if_exists=False,
            )
            after = self._count_points_for_doc(
                collection=collection,
                source_ref=metadata["source_ref"],
                domain=metadata["domain"],
                agent_scope=metadata["agent_scope"],
                doc_version=int(metadata["doc_version"]),
                is_active=True,
            )
            inserted_points = max(0, after - before)
            if inserted_points <= 0:
                # Compatibility fallback for providers/builds that fail to chunk inline text.
                tmp_path: Optional[Path] = None
                try:
                    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".txt", delete=False) as fh:
                        fh.write(ingest_text)
                        tmp_path = Path(fh.name)
                    knowledge.insert(
                        name=Path(source_ref).name[:120] or tmp_path.name,
                        path=str(tmp_path),
                        metadata=metadata,
                        reader=reader,
                        upsert=True,
                        skip_if_exists=False,
                    )
                    after_fallback = self._count_points_for_doc(
                        collection=collection,
                        source_ref=metadata["source_ref"],
                        domain=metadata["domain"],
                        agent_scope=metadata["agent_scope"],
                        doc_version=int(metadata["doc_version"]),
                        is_active=True,
                    )
                    inserted_points = max(0, after_fallback - before)
                    used_file_fallback = inserted_points > 0
                finally:
                    if tmp_path is not None:
                        try:
                            tmp_path.unlink(missing_ok=True)
                        except Exception:
                            pass

            if inserted_points <= 0:
                return {
                    "ok": False,
                    "message": (
                        "Ingestão de texto não gerou chunks no Qdrant "
                        f"(collection={collection}, source_ref={metadata['source_ref']}) "
                        "mesmo após fallback de arquivo."
                    ),
                }
            return {
                "ok": True,
                "collection": collection,
                "metadata": metadata,
                "deactivated_points": deactivated_points,
                "ingest_mode": "text",
                "inserted_points": inserted_points,
                "fallback_file_used": used_file_fallback,
            }
        except Exception as exc:
            return {"ok": False, "message": f"Falha na ingestão de texto: {exc}"}

    def ingest_file(
        self,
        *,
        collection: str,
        file_path: str,
        source_ref: str,
        domain: str,
        agent_scope: str,
        confidence: float,
        tags: List[str],
        doc_version: int,
        is_active: bool = True,
    ) -> Dict[str, Any]:
        if not self.enabled:
            return {"ok": False, "message": self.disabled_reason or "Knowledge desabilitado."}

        full_path = Path(file_path).expanduser().resolve()
        if not full_path.exists() or not full_path.is_file():
            return {"ok": False, "message": f"Arquivo não encontrado: {full_path}"}

        metadata = self._build_metadata(
            source_ref=source_ref,
            domain=domain,
            agent_scope=agent_scope,
            confidence=confidence,
            tags=tags,
            doc_version=doc_version,
            is_active=is_active,
        )

        deactivated_points = 0
        if int(doc_version) > 1:
            deactivated_points = self._deactivate_previous_versions(
                collection=collection,
                source_ref=metadata["source_ref"],
                domain=metadata["domain"],
                agent_scope=metadata["agent_scope"],
                keep_doc_version=int(doc_version),
            )

        before = self._count_points_for_doc(
            collection=collection,
            source_ref=metadata["source_ref"],
            domain=metadata["domain"],
            agent_scope=metadata["agent_scope"],
            doc_version=int(metadata["doc_version"]),
            is_active=True,
        )

        try:
            from agno.knowledge.chunking.fixed import FixedSizeChunking
            from agno.knowledge.reader.text_reader import TextReader

            reader = TextReader(chunking_strategy=FixedSizeChunking(self.chunk_size, self.chunk_overlap))
            knowledge = self._build_knowledge(collection)
            knowledge.insert(
                name=full_path.name,
                path=str(full_path),
                metadata=metadata,
                reader=reader,
                upsert=True,
                skip_if_exists=False,
            )
            after = self._count_points_for_doc(
                collection=collection,
                source_ref=metadata["source_ref"],
                domain=metadata["domain"],
                agent_scope=metadata["agent_scope"],
                doc_version=int(metadata["doc_version"]),
                is_active=True,
            )
            inserted_points = max(0, after - before)
            if inserted_points <= 0:
                return {
                    "ok": False,
                    "message": (
                        "Ingestão de arquivo não gerou chunks no Qdrant "
                        f"(collection={collection}, source_ref={metadata['source_ref']})."
                    ),
                }
            return {
                "ok": True,
                "collection": collection,
                "metadata": metadata,
                "deactivated_points": deactivated_points,
                "ingest_mode": "file",
                "path": str(full_path),
                "inserted_points": inserted_points,
            }
        except Exception as exc:
            return {"ok": False, "message": f"Falha na ingestão de arquivo: {exc}"}

    def ingest_url(
        self,
        *,
        collection: str,
        url: str,
        source_ref: str,
        domain: str,
        agent_scope: str,
        confidence: float,
        tags: List[str],
        doc_version: int,
        is_active: bool = True,
    ) -> Dict[str, Any]:
        if not self.enabled:
            return {"ok": False, "message": self.disabled_reason or "Knowledge desabilitado."}
        if not (url or "").strip():
            return {"ok": False, "message": "url é obrigatória."}

        metadata = self._build_metadata(
            source_ref=source_ref,
            domain=domain,
            agent_scope=agent_scope,
            confidence=confidence,
            tags=tags,
            doc_version=doc_version,
            is_active=is_active,
        )

        deactivated_points = 0
        if int(doc_version) > 1:
            deactivated_points = self._deactivate_previous_versions(
                collection=collection,
                source_ref=metadata["source_ref"],
                domain=metadata["domain"],
                agent_scope=metadata["agent_scope"],
                keep_doc_version=int(doc_version),
            )

        knowledge = self._build_knowledge(collection)
        before = self._count_points_for_doc(
            collection=collection,
            source_ref=metadata["source_ref"],
            domain=metadata["domain"],
            agent_scope=metadata["agent_scope"],
            doc_version=int(metadata["doc_version"]),
            is_active=True,
        )
        used_fallback = False

        try:
            from agno.knowledge.chunking.fixed import FixedSizeChunking
            from agno.knowledge.reader.website_reader import WebsiteReader

            reader = WebsiteReader(chunking_strategy=FixedSizeChunking(self.chunk_size, self.chunk_overlap))
            knowledge.insert(
                name=source_ref[:120] or url[:120],
                url=url,
                metadata=metadata,
                reader=reader,
                upsert=True,
                skip_if_exists=False,
            )
            after_url = self._count_points_for_doc(
                collection=collection,
                source_ref=metadata["source_ref"],
                domain=metadata["domain"],
                agent_scope=metadata["agent_scope"],
                doc_version=int(metadata["doc_version"]),
                is_active=True,
            )
            inserted_points = max(0, after_url - before)
            if inserted_points <= 0:
                if requests is None:
                    return {
                        "ok": False,
                        "message": (
                            "Ingestão URL não gerou chunks e requests indisponível para fallback de texto."
                        ),
                    }
                # Fallback robusto: baixa conteúdo e ingere como text_content.
                resp = requests.get(url, timeout=10)
                resp.raise_for_status()
                text_payload = (resp.text or "").strip()
                if not text_payload:
                    return {"ok": False, "message": "URL retornou conteúdo vazio para ingestão."}

                from agno.knowledge.reader.text_reader import TextReader

                text_reader = TextReader(chunking_strategy=FixedSizeChunking(self.chunk_size, self.chunk_overlap))
                knowledge.insert(
                    name=source_ref[:120] or url[:120],
                    text_content=text_payload,
                    metadata=metadata,
                    reader=text_reader,
                    upsert=True,
                    skip_if_exists=False,
                )
                after_fallback = self._count_points_for_doc(
                    collection=collection,
                    source_ref=metadata["source_ref"],
                    domain=metadata["domain"],
                    agent_scope=metadata["agent_scope"],
                    doc_version=int(metadata["doc_version"]),
                    is_active=True,
                )
                inserted_points = max(0, after_fallback - before)
                used_fallback = True

            if inserted_points <= 0:
                return {
                    "ok": False,
                    "message": (
                        "Ingestão de URL não gerou chunks no Qdrant mesmo após fallback "
                        f"(collection={collection}, source_ref={metadata['source_ref']})."
                    ),
                }
            return {
                "ok": True,
                "collection": collection,
                "metadata": metadata,
                "deactivated_points": deactivated_points,
                "ingest_mode": "url",
                "url": url,
                "inserted_points": inserted_points,
                "fallback_text_used": used_fallback,
            }
        except Exception as exc:
            return {"ok": False, "message": f"Falha na ingestão de URL: {exc}"}

    def search(
        self,
        *,
        query: str,
        collections: Optional[List[str]] = None,
        limit: Optional[int] = None,
        domain: str = "",
        agent_scope: str = "",
        include_inactive: bool = False,
    ) -> List[Dict[str, Any]]:
        if not self.enabled:
            return []

        selected_collections = [c for c in (collections or self.default_collections()) if c]
        if not selected_collections or not (query or "").strip():
            return []

        filters: Dict[str, Any] = {}
        if domain:
            filters["domain"] = _slug(domain, "general")
        if agent_scope:
            filters["agent_scope"] = _slug(agent_scope, self.default_agent)
        if not include_inactive:
            filters["is_active"] = True

        max_results = max(1, int(limit or self.max_results))
        hits: List[Dict[str, Any]] = []

        for collection in selected_collections:
            try:
                knowledge = self._build_knowledge(collection)
                docs = knowledge.search(query=query, max_results=max_results, filters=filters)
            except Exception:
                continue

            for doc in docs:
                meta_data = dict(getattr(doc, "meta_data", {}) or {})
                content = str(getattr(doc, "content", "") or "").strip()
                if not content:
                    continue
                hits.append(
                    {
                        "collection": collection,
                        "name": str(getattr(doc, "name", "") or ""),
                        "content": content,
                        "meta_data": meta_data,
                    }
                )

        return hits[:max_results]
