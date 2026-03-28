from __future__ import annotations

import inspect
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple
from urllib.parse import unquote, urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse

try:
    import psycopg
except Exception:  # pragma: no cover
    psycopg = None

try:
    import requests
except Exception:  # pragma: no cover
    requests = None

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    load_dotenv = None

if load_dotenv:
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

try:
    from agno.agent import Agent
    from agno.db.postgres import PostgresDb
    from agno.os import AgentOS
    from agno.os.settings import AgnoAPISettings
except Exception as exc:  # pragma: no cover
    raise RuntimeError(
        "Dependências do Agno não encontradas. Instale apps/os/requirements.txt antes de rodar."
    ) from exc

from src.agents.specialists import specialist_agent_specs
from src.kernel import KernelLoop
from src.kernel.capabilities import capability_health_report, critical_capability_health
from src.kernel.gate import apply_gate
from src.kernel.master_mode import (
    activate_master_mode,
    deactivate_master_mode,
    get_master_mode_state,
    master_mode_history,
)
from src.knowledge import KnowledgeManager
from src.memory import StructuredMemoryStore
from src.policies.config_store import read_policy_bundle, update_policy_config
from src.providers import build_llm_model
from src.tools import (
    DelegationToolkit,
    DesktopExecutorToolkit,
    DeviceFabricToolkit,
    KnowledgeToolkit,
    MemoryToolkit,
)
from src.tools.tool_map_loader import sync_tool_map_inventory
from src.ui import devices_status_payload, memory_graph_payload, session_console_payload
from src.ui import list_download_artifacts, list_pending_approvals, resolve_pending_approval
from src.ui import protocol_contracts_payload
from src.session.context import set_current_session_id

try:
    from packages.voice import build_voice_gateway_from_env
except Exception:  # pragma: no cover
    build_voice_gateway_from_env = None


@dataclass
class HealthResult:
    ok: bool
    message: str
    latency_ms: float | None = None


def _maybe_make_postgres_db(db_url: str) -> Any | None:
    """Build PostgresDb defensively across minor constructor signature differences."""
    if not db_url:
        return None

    sig = inspect.signature(PostgresDb.__init__)
    kwargs: Dict[str, Any] = {}

    if "db_url" in sig.parameters:
        kwargs["db_url"] = db_url
    elif "url" in sig.parameters:
        kwargs["url"] = db_url
    elif "connection_string" in sig.parameters:
        kwargs["connection_string"] = db_url
    else:
        return None

    return PostgresDb(**kwargs)


def _require_db_url() -> str:
    db_url = os.getenv("DB_URL", "").strip()
    if not db_url:
        raise RuntimeError("DB_URL é obrigatória na Fase 1 (Postgres como source of truth).")
    return db_url


def _safe_positive_int(value: str, default: int) -> int:
    try:
        parsed = int(value)
        if parsed <= 0:
            return default
        return parsed
    except Exception:
        return default


def _safe_non_negative_int(value: str, default: int) -> int:
    try:
        parsed = int(value)
        if parsed < 0:
            return default
        return parsed
    except Exception:
        return default


def _build_jarvis_agent(
    model_config: tuple[Any, Dict[str, Any]],
    db: Any,
    default_user_id: str,
    tools: List[Any],
    pre_hooks: List[Callable[..., Any]],
    post_hooks: List[Callable[..., Any]],
    knowledge: Any = None,
) -> Any:
    """Create the jarvis agent while handling API naming differences."""
    sig = inspect.signature(Agent.__init__)
    model, _provider_meta = model_config
    kwargs: Dict[str, Any] = {
        "name": "jarvis",
        "instructions": [
            "You are JARVIS Personal OS.",
            "Follow memory-first behavior.",
            "Prefer concise, actionable responses.",
            "Never fabricate evidence URLs or screenshot links. If a link is unavailable, instruct the user to check Session Console evidence.",
            "For destructive desktop actions (delete/move) or risky shell actions, do not ask textual confirmation in chat.",
            "Instead, call the corresponding desktop executor tool with approved=false to create a pending approval visible in Session Console.",
            "When user sends messages like 'confirm', 'ok', 'pode prosseguir', instruct them to approve in Pending Approvals UI (do not pretend execution happened).",
            "Do not call memory tools unless the user explicitly asks to inspect or change memory.",
            "Delegation policy is mandatory: when the user asks for research/sources/docs analysis, call run_agent_task with agent_id=research_agent before final response.",
            "Delegation policy is mandatory: when the user asks for implementation plan/markdown technical plan, call run_agent_task with agent_id=code_agent before final response.",
            "Delegation policy is mandatory: when the user asks desktop/browser/computer executor validation or smoke execution, call run_agent_task with agent_id=computer_agent before final response.",
            "If delegation policy applies, do not answer directly without the tool call.",
        ],
    }

    if "agent_id" in sig.parameters:
        kwargs["agent_id"] = "jarvis"
    elif "id" in sig.parameters:
        kwargs["id"] = "jarvis"

    if "model" in sig.parameters:
        kwargs["model"] = model

    if "markdown" in sig.parameters:
        kwargs["markdown"] = True

    if "db" in sig.parameters:
        kwargs["db"] = db

    if "user_id" in sig.parameters:
        kwargs["user_id"] = default_user_id

    if "tools" in sig.parameters:
        kwargs["tools"] = tools

    if "pre_hooks" in sig.parameters:
        kwargs["pre_hooks"] = pre_hooks

    if "post_hooks" in sig.parameters:
        kwargs["post_hooks"] = post_hooks

    if knowledge is not None and "knowledge" in sig.parameters:
        kwargs["knowledge"] = knowledge

    if "search_knowledge" in sig.parameters:
        kwargs["search_knowledge"] = True

    if "update_memory_on_run" in sig.parameters:
        kwargs["update_memory_on_run"] = False

    if "enable_session_summaries" in sig.parameters:
        kwargs["enable_session_summaries"] = True

    if "add_session_summary_to_context" in sig.parameters:
        kwargs["add_session_summary_to_context"] = True

    if "store_events" in sig.parameters:
        # Agno currently may emit CustomEvent objects that are not session-serializable
        # in Postgres for some hook paths. Keep runtime stable and audit via kernel_trace.
        kwargs["store_events"] = False

    return Agent(**kwargs)


def _build_specialist_agent(
    *,
    model_config: tuple[Any, Dict[str, Any]],
    db: Any,
    default_user_id: str,
    agent_id: str,
    name: str,
    instructions: List[str],
    tools: List[Any],
) -> Any:
    sig = inspect.signature(Agent.__init__)
    model, _provider_meta = model_config
    kwargs: Dict[str, Any] = {
        "name": name,
        "instructions": instructions,
    }

    if "agent_id" in sig.parameters:
        kwargs["agent_id"] = agent_id
    elif "id" in sig.parameters:
        kwargs["id"] = agent_id

    if "model" in sig.parameters:
        kwargs["model"] = model
    if "markdown" in sig.parameters:
        kwargs["markdown"] = True
    if "db" in sig.parameters:
        kwargs["db"] = db
    if "user_id" in sig.parameters:
        kwargs["user_id"] = default_user_id
    if "tools" in sig.parameters:
        kwargs["tools"] = tools
    if "update_memory_on_run" in sig.parameters:
        kwargs["update_memory_on_run"] = False
    if "enable_session_summaries" in sig.parameters:
        kwargs["enable_session_summaries"] = True
    if "add_session_summary_to_context" in sig.parameters:
        kwargs["add_session_summary_to_context"] = False
    if "store_events" in sig.parameters:
        kwargs["store_events"] = False

    return Agent(**kwargs)


def _build_agent_os(
    agents: list[Any],
    db: Any,
    settings: AgnoAPISettings,
) -> Any:
    """Build AgentOS defensively across constructor signature differences."""
    sig = inspect.signature(AgentOS.__init__)
    kwargs: Dict[str, Any] = {}

    if "agents" in sig.parameters:
        kwargs["agents"] = agents

    if "db" in sig.parameters:
        kwargs["db"] = db
    elif "database" in sig.parameters:
        kwargs["database"] = db

    if "settings" in sig.parameters:
        kwargs["settings"] = settings

    if "auto_provision_dbs" in sig.parameters:
        kwargs["auto_provision_dbs"] = True

    return AgentOS(**kwargs)


def _postgres_health(db_url: str) -> HealthResult:
    if not db_url:
        return HealthResult(ok=False, message="DB_URL não configurada")
    if psycopg is None:
        return HealthResult(ok=False, message="psycopg indisponível")

    normalized_url = (
        db_url.replace("postgresql+psycopg://", "postgresql://", 1)
        .replace("postgres+psycopg://", "postgresql://", 1)
        .strip()
    )
    parsed = urlparse(normalized_url)
    connect_kwargs: Dict[str, Any] = {}
    if parsed.scheme:
        connect_kwargs = {
            "host": parsed.hostname or "localhost",
            "port": parsed.port or 5432,
            "dbname": (parsed.path or "/").lstrip("/") or "postgres",
        }
        if parsed.username:
            connect_kwargs["user"] = unquote(parsed.username)
        if parsed.password:
            connect_kwargs["password"] = unquote(parsed.password)

    start = time.perf_counter()
    try:
        with psycopg.connect(**connect_kwargs) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        latency = (time.perf_counter() - start) * 1000
        return HealthResult(ok=True, message="postgres ok", latency_ms=round(latency, 2))
    except Exception as exc:
        return HealthResult(ok=False, message=f"postgres error: {exc}")


def _qdrant_health(qdrant_url: str) -> HealthResult:
    if not qdrant_url:
        return HealthResult(ok=False, message="QDRANT_URL não configurada")
    if requests is None:
        return HealthResult(ok=False, message="requests indisponível")

    ready_url = qdrant_url.rstrip("/") + "/readyz"
    start = time.perf_counter()
    try:
        resp = requests.get(ready_url, timeout=2)
        latency = (time.perf_counter() - start) * 1000
        if resp.ok:
            return HealthResult(ok=True, message="qdrant ok", latency_ms=round(latency, 2))
        return HealthResult(ok=False, message=f"qdrant status: {resp.status_code}")
    except Exception as exc:
        return HealthResult(ok=False, message=f"qdrant error: {exc}")


def _voice_health(voice_gateway: Any | None = None) -> HealthResult:
    if voice_gateway is not None and hasattr(voice_gateway, "health"):
        payload = voice_gateway.health()
        return HealthResult(
            ok=bool(payload.get("ok", False)),
            message=str(payload.get("message", "voice status unavailable")),
        )

    if build_voice_gateway_from_env is None:
        enabled = os.getenv("VOICE_ENABLED", "false").lower() == "true"
        provider = os.getenv("VOICE_PROVIDER", "local")
        if not enabled:
            return HealthResult(ok=True, message="voice disabled")
        return HealthResult(ok=True, message=f"voice enabled ({provider})")

    gateway = build_voice_gateway_from_env(os.environ)
    payload = gateway.health()
    return HealthResult(
        ok=bool(payload.get("ok", False)),
        message=str(payload.get("message", "voice status unavailable")),
    )


def _as_payload(item: HealthResult) -> Dict[str, Any]:
    return {
        "ok": item.ok,
        "message": item.message,
        "latency_ms": item.latency_ms,
    }


def _build_runtime() -> Tuple[Any, FastAPI]:
    db_url = _require_db_url()
    db = _maybe_make_postgres_db(db_url)
    if db is None:
        raise RuntimeError("Não foi possível inicializar PostgresDb com DB_URL.")

    default_user_id = os.getenv("DEFAULT_USER_ID", "matheus").strip() or "matheus"
    run_timeout_seconds = _safe_positive_int(os.getenv("RUN_TIMEOUT_SECONDS", "90"), default=90)
    os_security_key = os.getenv("OS_SECURITY_KEY", "").strip() or None
    settings = AgnoAPISettings(os_security_key=os_security_key)
    memory_store = StructuredMemoryStore(db_url=db_url)
    memory_store.init_schema()
    memory_store.bootstrap_defaults(default_user_id=default_user_id)

    knowledge_manager = KnowledgeManager(
        qdrant_url=os.getenv("QDRANT_URL", "").strip(),
        qdrant_api_key=os.getenv("QDRANT_API_KEY", "").strip() or None,
        default_agent="jarvis",
        chunk_size=_safe_positive_int(os.getenv("KNOWLEDGE_CHUNK_SIZE", "1200"), default=1200),
        chunk_overlap=_safe_non_negative_int(os.getenv("KNOWLEDGE_CHUNK_OVERLAP", "120"), default=120),
        max_results=_safe_positive_int(os.getenv("KNOWLEDGE_MAX_RESULTS", "5"), default=5),
    )
    voice_gateway = build_voice_gateway_from_env(os.environ) if build_voice_gateway_from_env is not None else None

    kernel_loop = KernelLoop(store=memory_store, knowledge=knowledge_manager)
    memory_toolkit = MemoryToolkit(store=memory_store)
    knowledge_toolkit = KnowledgeToolkit(store=memory_store, manager=knowledge_manager)
    plans_dir = Path(__file__).resolve().parents[2] / "docs" / "plans"
    runtime_dir = Path(__file__).resolve().parent / "runtime"
    delegation_toolkit = DelegationToolkit(store=memory_store, plans_dir=plans_dir)
    device_fabric_toolkit = DeviceFabricToolkit(store=memory_store, runtime_dir=runtime_dir)
    policy_dir = Path(__file__).resolve().parents[2] / "packages" / "policies"
    desktop_executor_toolkit = DesktopExecutorToolkit(
        store=memory_store,
        runtime_dir=runtime_dir,
        policy_dir=policy_dir,
    )
    tool_map_loader_state = sync_tool_map_inventory(
        store=memory_store,
        python_toolkits=[
            memory_toolkit,
            knowledge_toolkit,
            delegation_toolkit,
            device_fabric_toolkit,
            desktop_executor_toolkit,
        ],
    )

    def _extract_delete_target(message: str) -> str:
        text = str(message or "").strip()
        lowered = text.lower()
        delete_markers = ("delete", "delet", "apagar", "excluir", "remover", "remove")
        if not any(token in lowered for token in delete_markers):
            return ""
        # Capture first absolute path token from user message.
        match = re.search(r"(/[^\s\"'`]+)", text)
        if not match:
            return ""
        return str(match.group(1)).strip()

    def _has_pending_delete(session_id: str, target_path: str) -> bool:
        sid = (session_id or "").strip()
        target = (target_path or "").strip()
        if not sid or not target:
            return False
        rows = memory_store.query_memories(layer="training", status="active", limit=400)
        for row in rows:
            content = row.content if isinstance(row.content, dict) else {}
            if content.get("timeline_kind") != "desktop_step":
                continue
            if str(content.get("session_id") or "").strip() != sid:
                continue
            if str(content.get("tool_name") or "").strip() != "desktop_fs_delete":
                continue
            if str(content.get("status") or "").strip().lower() != "awaiting_confirmation":
                continue
            details = content.get("details", {}) if isinstance(content.get("details"), dict) else {}
            current_path = str(details.get("path") or details.get("target") or "").strip()
            if current_path == target:
                return True
        return False

    def _extract_browser_url(message: str) -> str:
        text = str(message or "").strip()
        lowered = text.lower()
        explicit = re.search(r"(https?://[^\s\"'`]+)", text, flags=re.IGNORECASE)
        if explicit:
            return str(explicit.group(1)).strip()
        if "linkedin" in lowered:
            return "https://www.linkedin.com"
        if "github" in lowered:
            return "https://github.com"
        if "google" in lowered:
            return "https://www.google.com"
        if any(token in lowered for token in ("browser", "navegador", "site", "abra o browser", "abrir browser")):
            return "https://duckduckgo.com"
        return ""

    def _extract_search_query(message: str) -> str:
        text = str(message or "").strip()
        match = re.search(r"(?:pesquise|search|procure)\s+(?:sobre\s+|por\s+)?(.+)", text, flags=re.IGNORECASE)
        if not match:
            return ""
        query = str(match.group(1)).strip()
        # Remove common tail prompts that are not part of query semantics.
        query = re.sub(r"\s+e\s+resuma.*$", "", query, flags=re.IGNORECASE).strip()
        query = re.sub(r"\s+e\s+me\s+resuma.*$", "", query, flags=re.IGNORECASE).strip()
        return query

    def _kernel_pre_hook(run_input: Any, run_context: Any, session: Any, agent: Any = None, **_: Any) -> None:
        started_at = time.perf_counter()
        set_current_session_id(str(getattr(run_context, "session_id", "") or "").strip())
        kernel_payload = kernel_loop.run_pre(
            run_input=run_input,
            run_context=run_context,
            session=session,
            default_user_id=default_user_id,
        )
        kernel_ctx = (
            kernel_payload.get("retrieved", {}).get("context_text", "")
            if isinstance(kernel_payload, dict)
            else ""
        )
        kernel_ctx = str(kernel_ctx or "").strip()
        if run_context.metadata is None:
            run_context.metadata = {}
        run_context.metadata["kernel_context_injected"] = bool(kernel_ctx)

        # Deterministic HITL bridge for UI flows:
        # if user asks to delete a file, create real pending approval via desktop executor
        # so Session Console/Pending Approvals always reflect actionable state.
        agent_name = str(getattr(agent, "agent_id", "") or getattr(agent, "name", "") or "").strip().lower()
        if agent_name in {"jarvis", ""}:
            message = ""
            if isinstance(kernel_payload, dict):
                normalized = kernel_payload.get("normalized", {}) if isinstance(kernel_payload.get("normalized"), dict) else {}
                message = str(normalized.get("message") or "")
                run_context.metadata["kernel_user_message"] = message
            if voice_gateway is not None:
                sid = str(getattr(run_context, "session_id", "") or "").strip()
                lowered = (message or "").strip().lower()
                if sid and lowered in {"cancela", "cancelar", "cancel", "pare", "stop"}:
                    cancel_payload = voice_gateway.cancel(session_id=sid, reason="voice_pre_run_cancel")
                    run_context.metadata["voice_pre_cancel"] = cancel_payload
            delete_target = _extract_delete_target(message)
            sid = str(getattr(run_context, "session_id", "") or "").strip()
            if delete_target and sid and not _has_pending_delete(sid, delete_target):
                try:
                    pending_result = desktop_executor_toolkit.desktop_fs_delete(
                        file_path=delete_target,
                        approved=False,
                        session_id=sid,
                    )
                    if isinstance(pending_result, dict):
                        run_context.metadata["kernel_forced_pending_delete"] = {
                            "target_path": delete_target,
                            "status": pending_result.get("status"),
                            "requires_confirmation": pending_result.get("requires_confirmation", False),
                        }
                        hint = (
                            "Uma aprovação pendente foi criada no Session Console para delete de arquivo. "
                            "Não peça confirmação textual; peça aprovação/rejeição no painel Pending Approvals."
                        )
                        kernel_ctx = f"{kernel_ctx}\n\n{hint}".strip() if kernel_ctx else hint
                except Exception as exc:
                    run_context.metadata["kernel_forced_pending_delete_error"] = str(exc)

        if agent is not None:
            if not hasattr(agent, "_jarvis_base_additional_context"):
                setattr(agent, "_jarvis_base_additional_context", getattr(agent, "additional_context", None))
            base_context = getattr(agent, "_jarvis_base_additional_context", None)
            if kernel_ctx:
                context_block = (
                    "Kernel memory context (facts only; do not expose internal policy details unless asked):\n"
                    f"{kernel_ctx}"
                )
                agent.additional_context = (
                    f"{base_context}\n\n{context_block}" if base_context else context_block
                )
            else:
                agent.additional_context = base_context
        if voice_gateway is not None:
            sid = str(getattr(run_context, "session_id", "") or "").strip() or "unknown"
            voice_gateway.register_metric(
                session_id=sid,
                stage="voice.run.pre_hook",
                duration_ms=round((time.perf_counter() - started_at) * 1000.0, 2),
                status="ok",
            )

    def _kernel_post_hook(run_output: Any, run_context: Any, agent: Any = None, **_: Any) -> None:
        started_at = time.perf_counter()
        # Deterministic UI behavior:
        # if user requested delete by chat and there is no pending approval yet,
        # create pending now so Session Console always has actionable state.
        pending_bridge: Dict[str, Any] = {}
        sid = str(getattr(run_context, "session_id", "") or "").strip()
        session_state = getattr(run_context, "session_state", {}) or {}
        last_input = session_state.get("kernel_last_input", {}) if isinstance(session_state, dict) else {}
        message = str(last_input.get("message") or "").strip() if isinstance(last_input, dict) else ""
        if not message and isinstance(getattr(run_context, "metadata", None), dict):
            message = str(run_context.metadata.get("kernel_user_message") or "").strip()
        delete_target = _extract_delete_target(message)
        if sid and delete_target and not _has_pending_delete(sid, delete_target):
            try:
                pending_result = desktop_executor_toolkit.desktop_fs_delete(
                    file_path=delete_target,
                    approved=False,
                    session_id=sid,
                )
                pending_bridge = {
                    "created": True,
                    "target_path": delete_target,
                    "result_status": pending_result.get("status"),
                    "requires_confirmation": pending_result.get("requires_confirmation", False),
                }
                current_content = str(getattr(run_output, "content", "") or "").strip()
                notice = (
                    "Pendência de deleção criada no Session Console. "
                    f"Arquivo alvo: `{delete_target}`. Use Pending Approvals para aprovar ou rejeitar."
                )
                if notice not in current_content:
                    run_output.content = f"{current_content}\n\n{notice}".strip() if current_content else notice
            except Exception as exc:
                pending_bridge = {"created": False, "target_path": delete_target, "error": str(exc)}

        # Deterministic bridge for browser/search requests in UI chat.
        browser_bridge: Dict[str, Any] = {}
        if sid and message:
            lowered = message.lower()
            wants_browser = any(token in lowered for token in ("browser", "navegador", "abra o browser", "abrir browser"))
            wants_search = any(token in lowered for token in ("pesquise", "search", "procure"))
            if wants_browser or wants_search:
                try:
                    url = _extract_browser_url(message)
                    query = _extract_search_query(message)
                    open_result: Dict[str, Any] | None = None
                    search_result: Dict[str, Any] | None = None
                    if wants_browser and url:
                        open_result = desktop_executor_toolkit.desktop_browser_open_url(
                            url=url,
                            mode="",  # honor configured execution mode
                            session_id=sid,
                        )
                        browser_bridge["open_result_status"] = open_result.get("status")
                        browser_bridge["open_url"] = url
                    if wants_search:
                        if not query:
                            query = message
                        search_result = desktop_executor_toolkit.desktop_browser_search_extract(
                            query=query,
                            max_results=5,
                            session_id=sid,
                        )
                        browser_bridge["search_result_status"] = search_result.get("status")
                        browser_bridge["search_count"] = search_result.get("count")
                        browser_bridge["search_query"] = query
                    if browser_bridge:
                        browser_bridge["created"] = True
                        summary_lines = ["Resultado operacional (Session Console):"]

                        if open_result is not None:
                            open_status = str(open_result.get("status") or "unknown")
                            open_url = str(open_result.get("url") or url or "").strip()
                            summary_lines.append(f"- browser_open_url: status={open_status} url={open_url}")
                            open_message = str(open_result.get("message") or "").strip()
                            if open_message:
                                summary_lines.append(f"  detalhe: {open_message}")

                        if search_result is not None:
                            search_status = str(search_result.get("status") or "unknown")
                            search_count = int(search_result.get("count", 0) or 0)
                            search_backend = str(search_result.get("backend") or "")
                            summary_lines.append(
                                f"- browser_search_extract: status={search_status} count={search_count} backend={search_backend}"
                            )
                            search_items = (
                                search_result.get("items", [])
                                if isinstance(search_result.get("items"), list)
                                else []
                            )
                            if search_items:
                                for item in search_items[:3]:
                                    if not isinstance(item, dict):
                                        continue
                                    title = str(item.get("title") or "").strip() or "(sem título)"
                                    item_url = str(item.get("url") or "").strip()
                                    if item_url:
                                        summary_lines.append(f"  - {title}: {item_url}")
                                    else:
                                        summary_lines.append(f"  - {title}")
                            search_message = str(search_result.get("message") or "").strip()
                            if search_message:
                                summary_lines.append(f"  detalhe: {search_message}")

                        summary_lines.append("Evidências disponíveis no Session Console.")
                        snippet = "\n".join(summary_lines)
                        if browser_bridge:
                            current_content = str(getattr(run_output, "content", "") or "").strip()
                            if snippet not in current_content:
                                run_output.content = (
                                    f"{current_content}\n\n{snippet}".strip() if current_content else snippet
                                )
                except Exception as exc:
                    browser_bridge = {"created": False, "error": str(exc)}

        kernel_output = kernel_loop.run_post(run_output=run_output, run_context=run_context)
        metadata = dict(getattr(run_output, "metadata", {}) or {})
        metadata["kernel_events"] = kernel_output.get("events", [])
        metadata["kernel_evidence"] = kernel_output.get("evidence", [])
        metadata["kernel_memory_writes"] = kernel_output.get("memory_writes", [])
        if pending_bridge:
            metadata["kernel_pending_bridge"] = pending_bridge
        if browser_bridge:
            metadata["kernel_browser_bridge"] = browser_bridge
        if voice_gateway is not None:
            sid_metric = str(getattr(run_context, "session_id", "") or "").strip() or "unknown"
            voice_gateway.register_metric(
                session_id=sid_metric,
                stage="voice.run.post_hook",
                duration_ms=round((time.perf_counter() - started_at) * 1000.0, 2),
                status="ok",
                meta={
                    "pending_bridge": bool(pending_bridge),
                    "browser_bridge": bool(browser_bridge),
                },
            )
        run_output.metadata = metadata
        if getattr(run_context, "session_state", None) is not None:
            run_output.session_state = run_context.session_state
        if agent is not None and hasattr(agent, "_jarvis_base_additional_context"):
            agent.additional_context = getattr(agent, "_jarvis_base_additional_context", None)
        set_current_session_id("")

    model_config = build_llm_model()
    jarvis = _build_jarvis_agent(
        model_config,
        db=db,
        default_user_id=default_user_id,
        tools=[memory_toolkit, knowledge_toolkit, delegation_toolkit, device_fabric_toolkit, desktop_executor_toolkit],
        pre_hooks=[_kernel_pre_hook],
        post_hooks=[_kernel_post_hook],
        knowledge=(knowledge_manager.get_knowledge("jarvis_global") if knowledge_manager.enabled else None),
    )
    specialist_agents = []
    tool_map = {
        "run_agent_task": delegation_toolkit,
        "execution_route_preview": device_fabric_toolkit,
        "device_list": device_fabric_toolkit,
        "desktop_shell_run": desktop_executor_toolkit,
        "desktop_browser_open_url": desktop_executor_toolkit,
    }
    for spec in specialist_agent_specs():
        specialist_tools = [tool_map[name] for name in spec.get("tool_names", []) if name in tool_map]
        specialist_agents.append(
            _build_specialist_agent(
                model_config=model_config,
                db=db,
                default_user_id=default_user_id,
                agent_id=str(spec["agent_id"]),
                name=str(spec["name"]),
                instructions=[str(item) for item in spec.get("instructions", [])],
                tools=specialist_tools,
            )
        )

    agent_os = _build_agent_os([jarvis, *specialist_agents], db=db, settings=settings)
    app = agent_os.get_app()

    @app.middleware("http")
    async def inject_user_context(request: Request, call_next):
        # Accept explicit user routing from clients; fallback is the agent default user.
        request_user = request.headers.get("X-User-ID", "").strip()
        if request_user:
            request.state.user_id = request_user
        return await call_next(request)

    @app.get("/health")
    def health() -> Dict[str, Any]:
        _model, provider_meta = model_config
        return {
            "status": "ok",
            "service": "jarvis-os",
            "timestamp": int(time.time()),
            "llm_provider": provider_meta["provider"],
            "llm_model": provider_meta["model"],
            "default_user_id": default_user_id,
        }

    @app.get("/health/postgres")
    def health_postgres() -> Dict[str, Any]:
        return _as_payload(_postgres_health(db_url))

    @app.get("/health/qdrant")
    def health_qdrant() -> Dict[str, Any]:
        return _as_payload(_qdrant_health(os.getenv("QDRANT_URL", "")))

    @app.get("/health/voice")
    def health_voice() -> Dict[str, Any]:
        return _as_payload(_voice_health(voice_gateway=voice_gateway))

    @app.get("/voice/config")
    def voice_config() -> Dict[str, Any]:
        if voice_gateway is None:
            return {"ok": False, "error": "voice_gateway_unavailable"}
        return {"ok": True, "config": voice_gateway.health()}

    @app.post("/voice/wakeword/calibrate")
    def voice_wakeword_calibrate(payload: Dict[str, Any]) -> Dict[str, Any]:
        if voice_gateway is None:
            return {"ok": False, "error": "voice_gateway_unavailable"}
        attempts = payload.get("attempts", [])
        if not isinstance(attempts, list):
            attempts = []
        return voice_gateway.calibrate_wakeword(
            session_id=str(payload.get("session_id", "")),
            attempts=attempts,
            threshold=payload.get("threshold"),
            chunk_size=payload.get("chunk_size"),
        )

    @app.post("/voice/vad/evaluate")
    def voice_vad_evaluate(payload: Dict[str, Any]) -> Dict[str, Any]:
        if voice_gateway is None:
            return {"ok": False, "error": "voice_gateway_unavailable"}
        levels = payload.get("levels", [])
        if not isinstance(levels, list):
            levels = []
        return voice_gateway.evaluate_vad(
            session_id=str(payload.get("session_id", "")),
            levels=levels,
            frame_ms=payload.get("frame_ms"),
            silence_threshold=payload.get("silence_threshold"),
            silence_frames=payload.get("silence_frames"),
        )

    @app.post("/voice/tts/incremental")
    def voice_tts_incremental(payload: Dict[str, Any]) -> Dict[str, Any]:
        if voice_gateway is None:
            return {"ok": False, "error": "voice_gateway_unavailable"}
        return voice_gateway.tts_incremental(
            session_id=str(payload.get("session_id", "")),
            text=str(payload.get("text", "")),
            max_chunk_chars=payload.get("max_chunk_chars"),
        )

    @app.post("/voice/cancel")
    def voice_cancel(payload: Dict[str, Any]) -> Dict[str, Any]:
        if voice_gateway is None:
            return {"ok": False, "error": "voice_gateway_unavailable"}
        return voice_gateway.cancel(
            session_id=str(payload.get("session_id", "")),
            reason=str(payload.get("reason", "")),
        )

    @app.post("/voice/metric")
    def voice_metric(payload: Dict[str, Any]) -> Dict[str, Any]:
        if voice_gateway is None:
            return {"ok": False, "error": "voice_gateway_unavailable"}
        return voice_gateway.register_metric(
            session_id=str(payload.get("session_id", "")),
            stage=str(payload.get("stage", "")),
            duration_ms=float(payload.get("duration_ms", 0.0) or 0.0),
            status=str(payload.get("status", "ok")),
            detail=str(payload.get("detail", "")),
            meta=payload.get("meta", {}) if isinstance(payload.get("meta"), dict) else {},
        )

    @app.get("/ui/voice/debug")
    def ui_voice_debug(session_id: str, limit: int = 200) -> Dict[str, Any]:
        if voice_gateway is None:
            return {"ok": False, "error": "voice_gateway_unavailable"}
        return voice_gateway.get_debug(session_id=session_id, limit=limit)

    @app.get("/health/llm")
    def health_llm() -> Dict[str, Any]:
        _model, provider_meta = model_config
        return {
            "ok": True,
            "provider": provider_meta.get("provider"),
            "model": provider_meta.get("model"),
            "host": provider_meta.get("host", provider_meta.get("base_url", "default")),
            "api_key_configured": provider_meta.get("api_key_configured", False),
        }

    @app.get("/health/security")
    def health_security() -> Dict[str, Any]:
        return {
            "ok": True,
            "security_key_configured": bool(os_security_key),
            "authorization_enabled": bool(getattr(settings, "authorization_enabled", False)),
            "mode": "security_key" if os_security_key else "none",
        }

    @app.get("/health/runtime")
    def health_runtime() -> Dict[str, Any]:
        return {
            "ok": True,
            "default_user_id": default_user_id,
            "run_timeout_seconds": run_timeout_seconds,
            "db_url_configured": bool(db_url),
        }

    @app.get("/health/memory")
    def health_memory() -> Dict[str, Any]:
        return memory_store.healthcheck()

    @app.get("/health/knowledge")
    def health_knowledge() -> Dict[str, Any]:
        return {
            "ok": knowledge_manager.enabled,
            "message": "knowledge ok" if knowledge_manager.enabled else (knowledge_manager.disabled_reason or "off"),
            "qdrant_url_configured": bool(os.getenv("QDRANT_URL", "").strip()),
            "default_collections": knowledge_manager.default_collections(),
        }

    @app.get("/health/tools")
    def health_tools() -> Dict[str, Any]:
        return {
            "ok": True,
            "message": "tool map loader synced",
            **tool_map_loader_state,
        }

    @app.get("/health/capabilities/critical")
    def health_capabilities_critical() -> Dict[str, Any]:
        return critical_capability_health(memory_store)

    @app.get("/health/capabilities/{capability_id}")
    def health_capability(capability_id: str) -> Dict[str, Any]:
        return capability_health_report(memory_store, capability_id=capability_id)

    @app.get("/health/device-fabric")
    def health_device_fabric() -> Dict[str, Any]:
        devices = device_fabric_toolkit.device_list(include_offline=True, limit=500)
        items = devices.get("items", []) if isinstance(devices.get("items"), list) else []
        online = [item for item in items if str(item.get("online_state", "")).strip().lower() == "online"]
        return {
            "ok": True,
            "message": "device fabric registry ok",
            "device_count": len(items),
            "online_count": len(online),
            "runtime_dir": str(runtime_dir),
        }

    @app.get("/health/desktop-executor")
    def health_desktop_executor() -> Dict[str, Any]:
        return desktop_executor_toolkit.health_info()

    def _tool_http_call(fn: Callable[..., Dict[str, Any]], **kwargs: Any) -> Dict[str, Any]:
        try:
            return fn(**kwargs)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"device-fabric error: {exc}") from exc

    def _set_default_listening_device(listening_device: str) -> Dict[str, Any]:
        device = str(listening_device or "").strip().lower()
        if device not in {"desktop", "mobile"}:
            raise ValueError("listening_device inválido: use desktop|mobile")
        content = {
            "listening_device": device,
            "updated_at": int(time.time()),
        }
        current = memory_store.get_latest_active(layer="jarvis_core", memory_type="listening_device.default")
        if current is None:
            created = memory_store.create_memory(
                layer="jarvis_core",
                type="listening_device.default",
                content=content,
                source="tool",
                confidence=1.0,
                tags=["ui", "listening_device", f"device:{device}"],
                idempotency_key=None,
            )
            return {"operation": "created", "record": created.record.model_dump(mode="json")}

        updated = memory_store.supersede_memory(
            memory_id=str(current.id),
            content=content,
            reason="Listening device updated from UI.",
            source="tool",
            confidence=1.0,
            tags=["ui", "listening_device", f"device:{device}"],
        )
        return {"operation": "updated", "record": updated.record.model_dump(mode="json")}

    def _get_default_listening_device() -> Dict[str, Any]:
        current = memory_store.get_latest_active(layer="jarvis_core", memory_type="listening_device.default")
        if current is None:
            return {"listening_device": "desktop", "source": "fallback"}
        content = current.content if isinstance(current.content, dict) else {}
        device = str(content.get("listening_device") or "desktop").strip().lower()
        if device not in {"desktop", "mobile"}:
            device = "desktop"
        return {
            "listening_device": device,
            "source": "memory",
            "record_id": str(current.id),
            "updated_at": current.updated_at.isoformat(),
        }

    @app.get("/device-fabric/devices")
    def device_fabric_devices(include_offline: bool = True, limit: int = 200) -> Dict[str, Any]:
        return _tool_http_call(device_fabric_toolkit.device_list, include_offline=include_offline, limit=limit)

    @app.post("/device-fabric/devices/register")
    def device_fabric_register(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            device_fabric_toolkit.device_register,
            device_id=str(payload.get("device_id", "")),
            device_type=str(payload.get("device_type", "desktop")),
            online_state=str(payload.get("online_state", "online")),
            trusted=bool(payload.get("trusted", True)),
            executor_endpoint=str(payload.get("executor_endpoint", "")),
            supported_capabilities_csv=str(payload.get("supported_capabilities_csv", "")),
            executors_csv=str(payload.get("executors_csv", "")),
            idempotency_key=str(payload.get("idempotency_key", "")).strip() or None,
        )

    @app.post("/device-fabric/devices/heartbeat")
    def device_fabric_heartbeat(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            device_fabric_toolkit.device_heartbeat,
            device_id=str(payload.get("device_id", "")),
            online_state=str(payload.get("online_state", "online")),
            executor_endpoint=str(payload.get("executor_endpoint", "")),
            supported_capabilities_csv=str(payload.get("supported_capabilities_csv", "")),
            executors_csv=str(payload.get("executors_csv", "")),
            heartbeat_id=str(payload.get("heartbeat_id", "")).strip() or None,
        )

    @app.get("/device-fabric/routing-rules")
    def device_fabric_routing_rules(only_enabled: bool = True, limit: int = 200) -> Dict[str, Any]:
        return _tool_http_call(device_fabric_toolkit.routing_rule_list, only_enabled=only_enabled, limit=limit)

    @app.post("/device-fabric/routing-rules/register")
    def device_fabric_register_rule(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            device_fabric_toolkit.routing_rule_register,
            rule_id=str(payload.get("rule_id", "")),
            capability_pattern=str(payload.get("capability_pattern", "*")),
            preferred_executor=str(payload.get("preferred_executor", "any")),
            fallback_executor=str(payload.get("fallback_executor", "pending")),
            require_online=bool(payload.get("require_online", True)),
            risk_level_max=str(payload.get("risk_level_max", "critical")),
            priority=int(payload.get("priority", 100) or 100),
            enabled=bool(payload.get("enabled", True)),
            conditions_json=str(payload.get("conditions_json", "{}")),
            idempotency_key=str(payload.get("idempotency_key", "")).strip() or None,
        )

    @app.post("/device-fabric/route/preview")
    def device_fabric_route_preview(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            device_fabric_toolkit.execution_route_preview,
            required_capabilities_csv=str(payload.get("required_capabilities_csv", "")),
            listening_device=str(payload.get("listening_device", "desktop")),
            risk_level=str(payload.get("risk_level", "medium")),
        )

    @app.post("/device-fabric/jobs/submit")
    def device_fabric_submit_job(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            device_fabric_toolkit.devicehub_submit_job,
            job_id=str(payload.get("job_id", "")),
            target_executor=str(payload.get("target_executor", "mobile")),
            target_device_id=str(payload.get("target_device_id", "")),
            steps_json=str(payload.get("steps_json", "[]")),
            payload_json=str(payload.get("payload_json", "{}")),
            approval_token=str(payload.get("approval_token", "")),
            deadline_iso=str(payload.get("deadline_iso", "")),
            timeout_seconds=int(payload.get("timeout_seconds", 120) or 120),
        )

    @app.get("/device-fabric/jobs/poll")
    def device_fabric_poll_jobs(device_id: str, executor_type: str = "", limit: int = 20) -> Dict[str, Any]:
        return _tool_http_call(
            device_fabric_toolkit.devicehub_poll_jobs,
            device_id=device_id,
            executor_type=executor_type,
            limit=limit,
        )

    @app.get("/device-fabric/jobs/{job_id}")
    def device_fabric_get_job(job_id: str) -> Dict[str, Any]:
        response = _tool_http_call(device_fabric_toolkit.devicehub_get_job, job_id=job_id)
        if not response.get("ok"):
            raise HTTPException(status_code=404, detail=response.get("message", "job_id não encontrado"))
        return response

    @app.post("/device-fabric/jobs/{job_id}/complete")
    def device_fabric_complete_job(job_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            device_fabric_toolkit.devicehub_complete_job,
            job_id=job_id,
            final_status=str(payload.get("final_status", "completed")),
            result_payload_json=str(payload.get("result_payload_json", "{}")),
            error=str(payload.get("error", "")),
            screenshot_ref=str(payload.get("screenshot_ref", "")),
            event_log_json=str(payload.get("event_log_json", "[]")),
        )

    @app.post("/device-fabric/actions/mobile-call")
    def device_fabric_mobile_call(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            device_fabric_toolkit.mobile_call_start,
            contact=str(payload.get("contact", "")),
            mobile_device_id=str(payload.get("mobile_device_id", "")),
            call_id=str(payload.get("call_id", "")),
            timeout_seconds=int(payload.get("timeout_seconds", 120) or 120),
            approval_token=str(payload.get("approval_token", "")),
        )

    @app.post("/device-fabric/actions/mobile-open-app")
    def device_fabric_mobile_open_app(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            device_fabric_toolkit.mobile_open_app,
            app_package=str(payload.get("app_package", "")),
            mobile_device_id=str(payload.get("mobile_device_id", "")),
            job_id=str(payload.get("job_id", "")),
            timeout_seconds=int(payload.get("timeout_seconds", 120) or 120),
        )

    @app.post("/device-fabric/actions/mobile-notify")
    def device_fabric_mobile_notify(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            device_fabric_toolkit.mobile_send_notification,
            title=str(payload.get("title", "")),
            body=str(payload.get("body", "")),
            mobile_device_id=str(payload.get("mobile_device_id", "")),
            job_id=str(payload.get("job_id", "")),
            timeout_seconds=int(payload.get("timeout_seconds", 120) or 120),
        )

    @app.post("/device-fabric/file-bridge/read")
    def device_fabric_desktop_read_file(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            device_fabric_toolkit.desktop_fs_read_file,
            file_path=str(payload.get("file_path", "")),
            max_bytes=int(payload.get("max_bytes", 65536) or 65536),
            allowed_roots_csv=str(payload.get("allowed_roots_csv", "")),
        )

    @app.post("/device-fabric/file-bridge/send-to-mobile")
    def device_fabric_send_file_to_mobile(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            device_fabric_toolkit.desktop_send_file_to_mobile,
            file_path=str(payload.get("file_path", "")),
            mobile_device_id=str(payload.get("mobile_device_id", "")),
            transfer_id=str(payload.get("transfer_id", "")),
            allowed_roots_csv=str(payload.get("allowed_roots_csv", "")),
        )

    @app.post("/device-fabric/file-bridge/upload-to-desktop")
    def device_fabric_upload_to_desktop(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            device_fabric_toolkit.mobile_upload_file_to_desktop,
            mobile_device_id=str(payload.get("mobile_device_id", "")),
            file_name=str(payload.get("file_name", "")),
            content_base64=str(payload.get("content_base64", "")),
            content_text=str(payload.get("content_text", "")),
            destination_subpath=str(payload.get("destination_subpath", "")),
        )

    @app.get("/desktop-executor/mode")
    def desktop_executor_mode_get(scope: str = "desktop") -> Dict[str, Any]:
        return _tool_http_call(desktop_executor_toolkit.execution_mode_get, scope=scope)

    @app.post("/desktop-executor/mode")
    def desktop_executor_mode_set(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            desktop_executor_toolkit.execution_mode_set,
            mode=str(payload.get("mode", "")),
            scope=str(payload.get("scope", "desktop")),
        )

    @app.post("/desktop-executor/shell/run")
    def desktop_executor_shell_run(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            desktop_executor_toolkit.desktop_shell_run,
            command=str(payload.get("command", "")),
            timeout_seconds=int(payload.get("timeout_seconds", 30) or 30),
            approved=bool(payload.get("approved", False)),
            cwd=str(payload.get("cwd", "")),
            mode=str(payload.get("mode", "auto")),
            allowed_roots_csv=str(payload.get("allowed_roots_csv", "")),
            session_id=str(payload.get("session_id", "")),
        )

    @app.post("/desktop-executor/fs/diff")
    def desktop_executor_fs_diff(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            desktop_executor_toolkit.desktop_fs_diff_preview,
            file_path=str(payload.get("file_path", "")),
            new_content=str(payload.get("new_content", "")),
            allowed_roots_csv=str(payload.get("allowed_roots_csv", "")),
            session_id=str(payload.get("session_id", "")),
        )

    @app.post("/desktop-executor/fs/apply")
    def desktop_executor_fs_apply(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            desktop_executor_toolkit.desktop_fs_apply_patch,
            file_path=str(payload.get("file_path", "")),
            new_content=str(payload.get("new_content", "")),
            expected_old_hash=str(payload.get("expected_old_hash", "")),
            allowed_roots_csv=str(payload.get("allowed_roots_csv", "")),
            session_id=str(payload.get("session_id", "")),
        )

    @app.post("/desktop-executor/fs/move")
    def desktop_executor_fs_move(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            desktop_executor_toolkit.desktop_fs_move,
            source_path=str(payload.get("source_path", "")),
            destination_path=str(payload.get("destination_path", "")),
            approved=bool(payload.get("approved", False)),
            allowed_roots_csv=str(payload.get("allowed_roots_csv", "")),
            session_id=str(payload.get("session_id", "")),
        )

    @app.post("/desktop-executor/fs/delete")
    def desktop_executor_fs_delete(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            desktop_executor_toolkit.desktop_fs_delete,
            file_path=str(payload.get("file_path", "")),
            approved=bool(payload.get("approved", False)),
            allowed_roots_csv=str(payload.get("allowed_roots_csv", "")),
            session_id=str(payload.get("session_id", "")),
        )

    @app.post("/desktop-executor/browser/open")
    def desktop_executor_browser_open(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            desktop_executor_toolkit.desktop_browser_open_url,
            url=str(payload.get("url", "")),
            mode=str(payload.get("mode", "auto")),
            session_id=str(payload.get("session_id", "")),
        )

    @app.post("/desktop-executor/browser/search")
    def desktop_executor_browser_search(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            desktop_executor_toolkit.desktop_browser_search_extract,
            query=str(payload.get("query", "")),
            max_results=int(payload.get("max_results", 5) or 5),
            mode=str(payload.get("mode", "")),
            session_id=str(payload.get("session_id", "")),
        )

    @app.get("/session-timeline/{session_id}")
    def desktop_session_timeline(session_id: str, limit: int = 500) -> Dict[str, Any]:
        return _tool_http_call(desktop_executor_toolkit.session_timeline_list, session_id=session_id, limit=limit)

    @app.get("/session-timeline/{session_id}/export")
    def desktop_session_timeline_export(session_id: str, export_format: str = "json") -> Dict[str, Any]:
        return _tool_http_call(
            desktop_executor_toolkit.session_timeline_export,
            session_id=session_id,
            export_format=export_format,
        )

    @app.get("/ui/session-console/{session_id}")
    def ui_session_console(session_id: str, timeline_limit: int = 300) -> Dict[str, Any]:
        return _tool_http_call(
            session_console_payload,
            store=memory_store,
            session_id=session_id,
            timeline_limit=timeline_limit,
        )

    @app.get("/ui/devices/status")
    def ui_devices_status(include_offline: bool = True, limit: int = 500) -> Dict[str, Any]:
        return _tool_http_call(
            devices_status_payload,
            store=memory_store,
            include_offline=include_offline,
            limit=limit,
        )

    @app.get("/ui/rules/routing")
    def ui_rules_routing(only_enabled: bool = True, limit: int = 200) -> Dict[str, Any]:
        return _tool_http_call(device_fabric_toolkit.routing_rule_list, only_enabled=only_enabled, limit=limit)

    @app.post("/ui/rules/routing")
    def ui_rules_routing_register(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            device_fabric_toolkit.routing_rule_register,
            rule_id=str(payload.get("rule_id", "")),
            capability_pattern=str(payload.get("capability_pattern", "*")),
            preferred_executor=str(payload.get("preferred_executor", "any")),
            fallback_executor=str(payload.get("fallback_executor", "pending")),
            require_online=bool(payload.get("require_online", True)),
            risk_level_max=str(payload.get("risk_level_max", "critical")),
            priority=int(payload.get("priority", 100) or 100),
            enabled=bool(payload.get("enabled", True)),
            conditions_json=str(payload.get("conditions_json", "{}")),
            idempotency_key=str(payload.get("idempotency_key", "")).strip() or None,
        )

    @app.get("/ui/rules/policies")
    def ui_rules_policies() -> Dict[str, Any]:
        return _tool_http_call(read_policy_bundle, policy_dir=policy_dir)

    @app.get("/ui/protocol/contracts")
    def ui_protocol_contracts(contract_id: str = "") -> Dict[str, Any]:
        return _tool_http_call(protocol_contracts_payload, contract_id=contract_id)

    @app.put("/ui/rules/policies/{policy_name}")
    def ui_rules_policy_update(policy_name: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            update_policy_config,
            policy_dir=policy_dir,
            policy_name=policy_name,
            payload=payload,
        )

    @app.post("/ui/approvals/preview")
    def ui_approvals_preview(payload: Dict[str, Any]) -> Dict[str, Any]:
        action_type = str(payload.get("action_type", "message")).strip().lower()
        listening_device = str(payload.get("listening_device", "desktop")).strip().lower() or "desktop"
        explicit_executor = str(payload.get("executor_target", "")).strip()
        inferred_executor = "mobile-main" if action_type.startswith("mobile_") else "desktop-main"
        executor_target = explicit_executor or inferred_executor
        risk_input = {
            "message_lower": str(payload.get("message", "")).strip().lower(),
            "listening_device": listening_device,
        }
        if action_type == "shell":
            command = str(payload.get("command", "")).strip()
            decision = desktop_executor_toolkit.executor.policy.evaluate_shell_command(command)
            base_gate = {
                "risk_level": decision.risk_level,
                "requires_confirmation": decision.requires_confirmation,
                "gate": decision.required_gate,
                "irreversible": bool(decision.blocked_hard),
                "reason": decision.reason,
                "action_type": action_type,
            }
            if decision.blocked_hard:
                return {
                    "ok": True,
                    "preview": {
                        **base_gate,
                        "blocked_hard": True,
                        "auto_approved_by_master": False,
                        "master_mode": get_master_mode_state(memory_store, scope=listening_device),
                        "executor_target": executor_target,
                    },
                }
            normalized = {
                "message_lower": command.lower(),
                "listening_device": listening_device,
            }
            gated = apply_gate(normalized, store=memory_store)
            return {
                "ok": True,
                "preview": {
                    **base_gate,
                    "blocked_hard": False,
                    "requires_confirmation": gated.get("requires_confirmation", base_gate["requires_confirmation"]),
                    "gate": gated.get("gate", base_gate["gate"]),
                    "auto_approved_by_master": gated.get("auto_approved_by_master", False),
                    "master_mode": gated.get("master_mode", {}),
                    "executor_target": executor_target,
                },
            }

        diff_preview = None
        if action_type == "fs_apply_patch":
            file_path = str(payload.get("file_path", "")).strip()
            if file_path and "new_content" in payload:
                try:
                    diff_data = desktop_executor_toolkit.executor.fs_diff_preview(
                        file_path=file_path,
                        new_content=str(payload.get("new_content", "")),
                        allowed_roots_csv=str(payload.get("allowed_roots_csv", "")),
                    )
                    diff_preview = {
                        "path": diff_data.get("path"),
                        "old_hash": diff_data.get("old_hash"),
                        "new_hash": diff_data.get("new_hash"),
                        "diff": str(diff_data.get("diff", ""))[:4000],
                    }
                except Exception as exc:
                    diff_preview = {"error": str(exc)}

        if action_type in {"fs_delete", "fs_move"}:
            risk_input["message_lower"] = "delete irreversible action"
        elif action_type in {"fs_apply_patch", "fs_diff", "mobile_call", "mobile_open_app"}:
            risk_input["message_lower"] = "edit patch update action"
        gated = apply_gate(risk_input, store=memory_store)
        gated["action_type"] = action_type
        gated["executor_target"] = executor_target
        if diff_preview is not None:
            gated["diff_preview"] = diff_preview
        return {"ok": True, "preview": gated}

    @app.get("/ui/approvals/pending")
    def ui_approvals_pending(session_id: str = "", limit: int = 100) -> Dict[str, Any]:
        return _tool_http_call(
            list_pending_approvals,
            store=memory_store,
            session_id=session_id,
            limit=limit,
        )

    @app.post("/ui/approvals/{approval_id}/decision")
    def ui_approvals_decision(approval_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            resolve_pending_approval,
            store=memory_store,
            toolkit=desktop_executor_toolkit,
            approval_id=approval_id,
            decision=str(payload.get("decision", "")),
            reason=str(payload.get("reason", "")),
            resolved_by=str(payload.get("resolved_by", "ui")),
        )

    @app.get("/ui/memory-graph")
    def ui_memory_graph(capability_id: str = "", limit: int = 600) -> Dict[str, Any]:
        return _tool_http_call(
            memory_graph_payload,
            store=memory_store,
            capability_id=capability_id,
            limit=limit,
        )

    @app.get("/ui/master-mode/status")
    def ui_master_mode_status(scope: str = "desktop") -> Dict[str, Any]:
        return _tool_http_call(get_master_mode_state, store=memory_store, scope=scope)

    @app.post("/ui/master-mode/activate")
    def ui_master_mode_activate(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            activate_master_mode,
            store=memory_store,
            scope=str(payload.get("scope", "desktop")),
            ttl_seconds=int(payload.get("ttl_seconds", 900) or 900),
            pin=str(payload.get("pin", "")),
            auto_approve_max_risk=str(payload.get("auto_approve_max_risk", "medium")),
        )

    @app.post("/ui/master-mode/deactivate")
    def ui_master_mode_deactivate(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(
            deactivate_master_mode,
            store=memory_store,
            scope=str(payload.get("scope", "desktop")),
            pin=str(payload.get("pin", "")),
        )

    @app.get("/ui/master-mode/history")
    def ui_master_mode_history(scope: str = "desktop", limit: int = 20) -> Dict[str, Any]:
        return _tool_http_call(master_mode_history, store=memory_store, scope=scope, limit=limit)

    @app.get("/ui/listening-device")
    def ui_get_listening_device() -> Dict[str, Any]:
        return _tool_http_call(_get_default_listening_device)

    @app.post("/ui/listening-device")
    def ui_set_listening_device(payload: Dict[str, Any]) -> Dict[str, Any]:
        return _tool_http_call(_set_default_listening_device, listening_device=str(payload.get("listening_device", "")))

    @app.get("/ui/downloads")
    def ui_list_downloads(limit: int = 100) -> Dict[str, Any]:
        return _tool_http_call(list_download_artifacts, runtime_dir=runtime_dir, limit=limit)

    @app.get("/device-fabric/artifacts/{artifact_name}")
    def device_fabric_download_artifact(artifact_name: str) -> FileResponse:
        safe_name = Path(artifact_name).name
        if not safe_name:
            raise HTTPException(status_code=400, detail="artifact_name inválido.")
        candidate = (runtime_dir / "device_bridge" / "outgoing" / safe_name).resolve()
        outgoing_root = (runtime_dir / "device_bridge" / "outgoing").resolve()
        try:
            candidate.relative_to(outgoing_root)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="artifact_name inválido.") from exc
        if not candidate.exists() or not candidate.is_file():
            raise HTTPException(status_code=404, detail="artifact não encontrado.")
        return FileResponse(path=str(candidate), filename=safe_name)

    return agent_os, app


agent_os, app = _build_runtime()


if __name__ == "__main__":
    host = os.getenv("AGENT_OS_HOST", "0.0.0.0")
    port = int(os.getenv("AGENT_OS_PORT", "8000"))
    reload_flag = os.getenv("AGENT_OS_RELOAD", "true").lower() == "true"

    # Serve through AgentOS to expose standard runs/sessions/memories/knowledge APIs.
    agent_os.serve(app="agno_os:app", host=host, port=port, reload=reload_flag)
