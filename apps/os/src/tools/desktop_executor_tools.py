from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from agno.tools.toolkit import Toolkit

from src.executors.desktop_executor import DesktopExecutor
from src.memory import StructuredMemoryStore
from src.session.context import resolve_session_id
from src.session.timeline import export_session_timeline, session_timeline_payload


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slug(value: str, fallback: str = "item") -> str:
    raw = (value or "").strip().lower()
    cleaned = re.sub(r"[^a-z0-9]+", ".", raw).strip(".")
    return cleaned or fallback


class DesktopExecutorToolkit(Toolkit):
    def __init__(self, store: StructuredMemoryStore, runtime_dir: Path, policy_dir: Path):
        self.store = store
        self.runtime_dir = runtime_dir
        self.policy_dir = policy_dir
        self.export_dir = self.runtime_dir / "session_exports"
        self.export_dir.mkdir(parents=True, exist_ok=True)
        self.executor = DesktopExecutor(runtime_dir=runtime_dir, policy_dir=policy_dir)
        super().__init__(
            name="desktop_executor_toolkit",
            tools=[
                self.execution_mode_set,
                self.execution_mode_get,
                self.desktop_shell_run,
                self.desktop_fs_diff_preview,
                self.desktop_fs_apply_patch,
                self.desktop_fs_move,
                self.desktop_fs_delete,
                self.desktop_browser_open_url,
                self.desktop_browser_search_extract,
                self.session_timeline_list,
                self.session_timeline_export,
            ],
            requires_confirmation_tools=["desktop_fs_move", "desktop_fs_delete"],
        )

    def _configured_mode(self, scope: str = "desktop") -> str:
        row = self.store.get_latest_active(layer="jarvis_core", memory_type=f"execution_mode.{_slug(scope)}")
        if row is None or not isinstance(row.content, dict):
            return ""
        return str(row.content.get("mode", "")).strip().lower()

    def _upsert_mode(self, scope: str, mode: str) -> Dict[str, Any]:
        memory_type = f"execution_mode.{_slug(scope)}"
        content = {"scope": scope, "mode": mode, "updated_at": _utc_iso()}
        current = self.store.get_latest_active(layer="jarvis_core", memory_type=memory_type)
        if current is None:
            created = self.store.create_memory(
                layer="jarvis_core",
                type=memory_type,
                content=content,
                source="tool",
                confidence=1.0,
                tags=["execution_mode", f"scope:{scope}", f"mode:{mode}"],
            )
            return {"operation": "created", "record": created.record.model_dump(mode="json")}
        if isinstance(current.content, dict) and current.content.get("mode") == mode:
            return {"operation": "unchanged", "record": current.model_dump(mode="json")}
        updated = self.store.supersede_memory(
            memory_id=str(current.id),
            content=content,
            reason="execution mode updated",
            source="tool",
            confidence=1.0,
            tags=["execution_mode", f"scope:{scope}", f"mode:{mode}"],
        )
        return {"operation": "updated", "record": updated.record.model_dump(mode="json")}

    def _collect_evidence_refs(self, payload: Dict[str, Any]) -> List[Dict[str, Any]]:
        refs: List[Dict[str, Any]] = []
        if payload.get("evidence_ref"):
            refs.append({"kind": "tool_evidence", "ref": payload.get("evidence_ref")})
        if payload.get("screenshot_before_ref"):
            refs.append({"kind": "screenshot_before", "ref": payload.get("screenshot_before_ref")})
        if payload.get("screenshot_after_ref"):
            refs.append({"kind": "screenshot_after", "ref": payload.get("screenshot_after_ref")})
        return refs

    def _timeline_write(
        self,
        *,
        session_id: str,
        tool_name: str,
        status: str,
        execution_mode: str,
        details: Dict[str, Any],
        evidence_refs: List[Dict[str, Any]],
    ) -> None:
        sid = resolve_session_id(session_id)
        if not sid:
            return
        now = _utc_iso()
        content = {
            "timeline_kind": "desktop_step",
            "session_id": sid,
            "step_id": f"step-{uuid4().hex[:8]}",
            "tool_name": tool_name,
            "executor_device": "desktop-local",
            "status": status,
            "execution_mode": execution_mode,
            "started_at": now,
            "finished_at": now,
            "evidence_refs": evidence_refs,
            "details": details,
        }
        self.store.create_memory(
            layer="training",
            type=f"timeline.{_slug(sid)}.{uuid4().hex[:10]}",
            content=content,
            source="tool",
            confidence=0.95,
            tags=["timeline", f"session:{sid}", f"tool:{tool_name}", f"status:{status}"],
        )

    def _effective_session_id(self, session_id: str) -> str:
        return resolve_session_id(session_id)

    def health_info(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "policy_dir": str(self.policy_dir.resolve()),
            "runtime_dir": str(self.runtime_dir.resolve()),
            "allowed_shell_commands": self.executor.policy.allowed_shell_commands(),
            "allowed_filesystem_roots": self.executor.policy.allowed_filesystem_roots(),
            "danger_patterns": self.executor.policy.danger_deny_patterns(),
        }

    def execution_mode_set(self, mode: str, scope: str = "desktop") -> Dict[str, Any]:
        """Define modo de execução desktop: auto|interactive|background."""
        normalized = (mode or "").strip().lower()
        if normalized not in {"auto", "interactive", "background"}:
            raise ValueError("mode inválido: use auto|interactive|background")
        return self._upsert_mode(scope=scope or "desktop", mode=normalized)

    def execution_mode_get(self, scope: str = "desktop") -> Dict[str, Any]:
        """Consulta modo de execução desktop configurado."""
        configured = self._configured_mode(scope=scope or "desktop")
        return {
            "scope": scope or "desktop",
            "configured_mode": configured or None,
            "effective_fallback": "auto",
        }

    def desktop_shell_run(
        self,
        command: str,
        timeout_seconds: int = 30,
        approved: bool = False,
        cwd: str = "",
        mode: str = "auto",
        allowed_roots_csv: str = "",
        session_id: str = "",
    ) -> Dict[str, Any]:
        """Executa comando shell com policy/risk, timeout e evidência stdout/stderr."""
        sid = self._effective_session_id(session_id)
        result = self.executor.shell_run(
            command=command,
            timeout_seconds=timeout_seconds,
            approved=approved,
            cwd=cwd,
            requested_mode=mode,
            configured_mode=self._configured_mode("desktop"),
            allowed_roots_csv=allowed_roots_csv,
        )
        self._timeline_write(
            session_id=sid,
            tool_name="desktop_shell_run",
            status=str(result.get("status", "unknown")),
            execution_mode=str(result.get("execution_mode", "auto")),
            details={
                "command": command,
                "returncode": result.get("returncode"),
                "risk_level": result.get("risk_level"),
                "required_gate": result.get("required_gate"),
            },
            evidence_refs=self._collect_evidence_refs(result),
        )
        return result

    def desktop_fs_diff_preview(
        self,
        file_path: str,
        new_content: str,
        allowed_roots_csv: str = "",
        session_id: str = "",
    ) -> Dict[str, Any]:
        """Mostra diff obrigatório para patch de arquivo em root permitida."""
        sid = self._effective_session_id(session_id)
        result = self.executor.fs_diff_preview(
            file_path=file_path,
            new_content=new_content,
            allowed_roots_csv=allowed_roots_csv,
        )
        self._timeline_write(
            session_id=sid,
            tool_name="desktop_fs_diff_preview",
            status="preview",
            execution_mode=self._configured_mode("desktop") or "auto",
            details={"path": file_path, "new_hash": result.get("new_hash")},
            evidence_refs=[],
        )
        return result

    def desktop_fs_apply_patch(
        self,
        file_path: str,
        new_content: str,
        expected_old_hash: str = "",
        allowed_roots_csv: str = "",
        session_id: str = "",
    ) -> Dict[str, Any]:
        """Aplica patch com diff/evidência; aborta em conflito de hash esperado."""
        sid = self._effective_session_id(session_id)
        result = self.executor.fs_apply_patch(
            file_path=file_path,
            new_content=new_content,
            expected_old_hash=expected_old_hash,
            allowed_roots_csv=allowed_roots_csv,
        )
        self._timeline_write(
            session_id=sid,
            tool_name="desktop_fs_apply_patch",
            status=str(result.get("status", "unknown")),
            execution_mode=self._configured_mode("desktop") or "auto",
            details={"path": file_path, "old_hash": result.get("old_hash"), "new_hash": result.get("new_hash")},
            evidence_refs=self._collect_evidence_refs(result),
        )
        return result

    def desktop_fs_move(
        self,
        source_path: str,
        destination_path: str,
        approved: bool = False,
        allowed_roots_csv: str = "",
        session_id: str = "",
    ) -> Dict[str, Any]:
        """Move arquivo com gate obrigatório de confirmação."""
        sid = self._effective_session_id(session_id)
        result = self.executor.fs_move(
            source_path=source_path,
            destination_path=destination_path,
            approved=approved,
            allowed_roots_csv=allowed_roots_csv,
        )
        self._timeline_write(
            session_id=sid,
            tool_name="desktop_fs_move",
            status=str(result.get("status", "unknown")),
            execution_mode=self._configured_mode("desktop") or "auto",
            details={"source": source_path, "destination": destination_path},
            evidence_refs=self._collect_evidence_refs(result),
        )
        return result

    def desktop_fs_delete(
        self,
        file_path: str,
        approved: bool = False,
        allowed_roots_csv: str = "",
        session_id: str = "",
    ) -> Dict[str, Any]:
        """Delete de arquivo com gate obrigatório de confirmação."""
        sid = self._effective_session_id(session_id)
        result = self.executor.fs_delete(
            file_path=file_path,
            approved=approved,
            allowed_roots_csv=allowed_roots_csv,
        )
        self._timeline_write(
            session_id=sid,
            tool_name="desktop_fs_delete",
            status=str(result.get("status", "unknown")),
            execution_mode=self._configured_mode("desktop") or "auto",
            details={"path": file_path},
            evidence_refs=self._collect_evidence_refs(result),
        )
        return result

    def desktop_browser_open_url(
        self,
        url: str,
        mode: str = "auto",
        session_id: str = "",
    ) -> Dict[str, Any]:
        """Navega URL e registra screenshot before/after (fallback quando Playwright indisponível)."""
        sid = self._effective_session_id(session_id)
        result = self.executor.browser_open_url(
            url=url,
            requested_mode=mode,
            configured_mode=self._configured_mode("desktop"),
        )
        self._timeline_write(
            session_id=sid,
            tool_name="desktop_browser_open_url",
            status=str(result.get("status", "unknown")),
            execution_mode=str(result.get("execution_mode", mode)),
            details={"url": url, "event_log": result.get("event_log", [])},
            evidence_refs=self._collect_evidence_refs(result),
        )
        return result

    def desktop_browser_search_extract(
        self,
        query: str,
        max_results: int = 5,
        mode: str = "",
        session_id: str = "",
    ) -> Dict[str, Any]:
        """Pesquisa web e extrai resultados com evidência auditável."""
        sid = self._effective_session_id(session_id)
        result = self.executor.browser_search_extract(
            query=query,
            max_results=max_results,
            requested_mode=mode,
            configured_mode=self._configured_mode("desktop"),
        )
        self._timeline_write(
            session_id=sid,
            tool_name="desktop_browser_search_extract",
            status=str(result.get("status", "unknown")),
            execution_mode=str(result.get("execution_mode", self._configured_mode("desktop") or "auto")),
            details={
                "query": query,
                "count": result.get("count", 0),
                "backend": result.get("backend"),
                "errors": result.get("errors", []),
            },
            evidence_refs=self._collect_evidence_refs(result),
        )
        return result

    def session_timeline_list(self, session_id: str, limit: int = 500) -> Dict[str, Any]:
        """Lista timeline por step (tool/device/status/evidence) da sessão."""
        return session_timeline_payload(store=self.store, session_id=session_id, limit=limit)

    def session_timeline_export(self, session_id: str, export_format: str = "json") -> Dict[str, Any]:
        """Exporta timeline da sessão em JSON ou Markdown."""
        return export_session_timeline(
            store=self.store,
            session_id=session_id,
            export_format=export_format,
            output_dir=self.export_dir,
        )
