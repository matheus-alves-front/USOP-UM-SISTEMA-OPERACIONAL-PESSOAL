from __future__ import annotations

from dataclasses import asdict
import re
from typing import Any, Dict, List, Optional

from .capabilities import capability_check
from .contracts import KernelEvent, KernelInput
from .execute import execute_plan
from .gate import apply_gate
from .memory_write import memory_write_policy
from .normalize import normalize
from .plan import build_plan
from .respond import respond
from .retrieve import retrieve
from .route import route_plan
from .routines import evaluate_routines
from src.knowledge import KnowledgeManager
from src.memory import StructuredMemoryStore


class KernelLoop:
    def __init__(self, store: StructuredMemoryStore, knowledge: Optional[KnowledgeManager] = None):
        self.store = store
        self.knowledge = knowledge

    def _event(self, step: str, status: str, details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return asdict(KernelEvent(step=step, status=status, details=details or {}))

    def _extract_message(self, run_input: Any) -> str:
        if hasattr(run_input, "input_content"):
            content = getattr(run_input, "input_content")
            if isinstance(content, str):
                return content
            return str(content)
        if hasattr(run_input, "input_content_string"):
            return str(run_input.input_content_string())
        return str(run_input)

    def _route_context_note(self, routed: Dict[str, Any]) -> str:
        steps = routed.get("steps", []) if isinstance(routed.get("steps"), list) else []
        pending = [step for step in steps if str(step.get("route_status", "")).strip().lower() != "routed"]
        if not pending:
            return ""

        lines = [
            "Estado de execução cross-device:",
            "Há steps pendentes por indisponibilidade de executor:",
        ]
        for step in pending[:4]:
            lines.append(
                "- step={step} capability={cap} reason={reason}".format(
                    step=step.get("step_id"),
                    cap=step.get("required_capability"),
                    reason=step.get("route_reason"),
                )
            )
        lines.append(
            "Instrução: informe indisponibilidade operacional e proponha fallback (pending/retry), "
            "sem alegar execução concluída."
        )
        return "\n".join(lines)

    def _pending_execution_notice(self, trace: Dict[str, Any]) -> str:
        route = trace.get("route", {}) if isinstance(trace, dict) else {}
        steps = route.get("steps", []) if isinstance(route.get("steps"), list) else []
        has_pending = any(str(step.get("route_status", "")).strip().lower() != "routed" for step in steps)
        execute = trace.get("execute", {}) if isinstance(trace.get("execute"), dict) else {}
        execute_status = str(execute.get("status") or "").strip().lower()
        has_waiting_confirmation = execute_status == "awaiting_confirmation"

        if not has_pending and not has_waiting_confirmation:
            return ""
        if has_waiting_confirmation:
            return (
                "Nota operacional: existe ação aguardando confirmação no Session Console. "
                "Sem aprovação explícita, a execução não continua."
            )
        return (
            "Nota operacional: o executor necessário está indisponível no momento; "
            "a ação foi mantida como pendente para retry/fallback."
        )

    def _sanitize_final_text(self, final_text: str) -> str:
        text = str(final_text or "")
        if not text:
            return text

        # Defensive guard: prevent fake placeholder evidence URLs from leaking to user output.
        if "example.com/evidence" in text:
            text = re.sub(
                r"!\[[^\]]*\]\(https?://example\.com/evidence[^)]*\)",
                "(evidência disponível no Session Console)",
                text,
                flags=re.IGNORECASE,
            )
            text = re.sub(
                r"https?://example\.com/evidence[^\s)\]]*",
                "(evidência disponível no Session Console)",
                text,
                flags=re.IGNORECASE,
            )
            if "Session Console" not in text:
                text = (
                    f"{text}\n\n"
                    "Nota: links de evidência devem ser consultados no Session Console da sessão atual."
                ).strip()

        # Also block relative/fake evidence markdown emitted by model hallucination.
        if re.search(r"!\[[^\]]*\]\(?/?evidence/desktop/[^)\s]+", text, flags=re.IGNORECASE):
            text = re.sub(
                r"!\[[^\]]*\]\(?/?evidence/desktop/[^)\s]+\)?",
                "(evidência disponível no Session Console)",
                text,
                flags=re.IGNORECASE,
            )
            if "Session Console" not in text:
                text = (
                    f"{text}\n\n"
                    "Nota: consulte as evidências reais no Session Console da sessão atual."
                ).strip()
        return text

    def _fallback_final_text(self, run_context: Any, trace: Dict[str, Any]) -> str:
        metadata = getattr(run_context, "metadata", {}) or {}
        forced_pending = metadata.get("kernel_forced_pending_delete", {})
        if isinstance(forced_pending, dict) and forced_pending:
            target = str(forced_pending.get("target_path") or "").strip()
            status = str(forced_pending.get("status") or "").strip().lower()
            if status == "awaiting_confirmation":
                return (
                    "Solicitação de exclusão registrada com aprovação pendente no Session Console. "
                    f"Arquivo alvo: `{target}`. Use Pending Approvals para aprovar ou rejeitar."
                )

        pending_notice = self._pending_execution_notice(trace)
        if pending_notice:
            return pending_notice

        return "Operação processada. Consulte o Session Console para detalhes de execução e evidências."

    def _default_listening_device(self) -> str:
        row = self.store.get_latest_active(layer="jarvis_core", memory_type="listening_device.default")
        if row is None:
            return "desktop"
        content = row.content if isinstance(row.content, dict) else {}
        value = str(content.get("listening_device") or "").strip().lower()
        if value in {"desktop", "mobile"}:
            return value
        return "desktop"

    def run_pre(
        self,
        *,
        run_input: Any,
        run_context: Any,
        session: Any,
        default_user_id: str,
    ) -> Dict[str, Any]:
        message = self._extract_message(run_input)
        metadata = run_context.metadata or {}
        listening_device = str(metadata.get("listening_device") or "").strip().lower()
        if listening_device not in {"desktop", "mobile"}:
            listening_device = self._default_listening_device()

        kernel_input = KernelInput(
            message=message,
            user_id=(run_context.user_id or default_user_id or "matheus"),
            session_id=run_context.session_id,
            listening_device=listening_device,
            client_device_id=str(metadata.get("client_device_id", "unknown")),
        )

        events: List[Dict[str, Any]] = []

        normalized = normalize(kernel_input)
        session_history = getattr(session, "chat_history", None)
        try:
            session_start = len(session_history or []) == 0
        except Exception:
            session_start = not bool(session_history)
        normalized["session_start"] = session_start
        events.append(self._event("normalize", "ok", {"intent": normalized.get("intent")}))

        session_summary = None
        if getattr(session, "summary", None) is not None and getattr(session.summary, "summary", None):
            session_summary = str(session.summary.summary)

        retrieved = retrieve(
            self.store,
            normalized,
            session_summary=session_summary,
            knowledge=self.knowledge,
        )
        events.append(
            self._event(
                "retrieve",
                "ok",
                {
                    "layers": retrieved.get("retrieved_layers", []),
                    "has_identity": retrieved.get("identity") is not None,
                    "has_session_summary": bool(session_summary),
                    "knowledge_hits": len(retrieved.get("knowledge_hits", []) or []),
                },
            )
        )

        routines = evaluate_routines(self.store, normalized)
        events.append(self._event("routines", "ok", {"triggered": routines}))

        capabilities = capability_check(self.store, normalized)
        events.append(
            self._event(
                "capability_check",
                "ok",
                {
                    "required_capability": capabilities.get("required_capability"),
                    "status": capabilities.get("status"),
                    "pending_registered": capabilities.get("pending_registered", False),
                    "pending_memory_id": capabilities.get("pending_memory_id"),
                },
            )
        )

        plan = build_plan(normalized, capabilities)
        events.append(self._event("plan", "ok", {"steps": plan}))

        routed = route_plan(normalized, plan, store=self.store)
        events.append(
            self._event(
                "route",
                "ok",
                {"default_executor": routed.get("default_executor"), "steps": routed.get("steps", [])},
            )
        )

        gate = apply_gate(normalized, store=self.store)
        events.append(self._event("gate", "ok", gate))

        execution = execute_plan(
            normalized=normalized,
            routed_plan=routed,
            gate_result=gate,
        )
        events.append(self._event("execute", "ok", execution))

        # Keep retrieved context in metadata to be injected as additional system context
        # by the runtime hook, without mutating the user message/history.
        context_text = retrieved.get("context_text", "")
        route_note = self._route_context_note(routed)
        if route_note:
            context_text = f"{context_text}\n\n{route_note}".strip() if context_text else route_note

        if run_context.session_state is None:
            run_context.session_state = {}
        run_context.session_state["kernel_last_input"] = asdict(kernel_input)
        run_context.session_state["kernel_trace"] = {
            "events": events,
            "stage": "pre",
            "plan": plan,
            "route": routed,
            "gate": gate,
            "execute": execution,
        }

        if run_context.metadata is None:
            run_context.metadata = {}
        run_context.metadata["kernel"] = {
            "input": asdict(kernel_input),
            "plan": plan,
            "route": routed,
            "gate": gate,
            "retrieved_layers": retrieved.get("retrieved_layers", []),
            "context_text": context_text,
        }

        return {
            "kernel_input": asdict(kernel_input),
            "normalized": normalized,
            "retrieved": retrieved,
            "routines": routines,
            "capabilities": capabilities,
            "plan": plan,
            "route": routed,
            "gate": gate,
            "execute": execution,
            "events": events,
        }

    def run_post(
        self,
        *,
        run_output: Any,
        run_context: Any,
    ) -> Dict[str, Any]:
        if run_context.session_state is None:
            run_context.session_state = {}

        trace = run_context.session_state.get("kernel_trace", {})
        events: List[Dict[str, Any]] = list(trace.get("events", []))

        write_result = memory_write_policy()
        events.append(self._event("memory_write", "ok", write_result))

        final_text = str(getattr(run_output, "content", "") or "")
        if not final_text.strip():
            final_text = self._fallback_final_text(run_context, trace)
        final_text = self._sanitize_final_text(final_text)
        pending_notice = self._pending_execution_notice(trace)
        if pending_notice and pending_notice not in final_text:
            final_text = f"{final_text}\n\n{pending_notice}".strip()

        output_contract = respond(
            final_text=final_text,
            events=events,
            evidence=list(trace.get("execute", {}).get("evidence", [])),
            memory_writes=write_result.get("memory_writes", []),
        )
        events.append(self._event("respond", "ok", {"final_text_len": len(output_contract.final_text)}))

        run_context.session_state["kernel_trace"] = {"events": events, "stage": "post"}
        run_context.session_state["kernel_last_output"] = {
            "final_text": output_contract.final_text,
            "events": output_contract.events,
            "evidence": output_contract.evidence,
            "memory_writes": output_contract.memory_writes,
        }
        return run_context.session_state["kernel_last_output"]
