from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from src.memory import StructuredMemoryStore
from src.tools.desktop_executor_tools import DesktopExecutorToolkit


def _timeline_content(record: Any) -> Dict[str, Any]:
    content = record.content if isinstance(getattr(record, "content", None), dict) else {}
    if content.get("timeline_kind") != "desktop_step":
        raise ValueError("approval_id não referencia step de timeline desktop.")
    return content


def _normalize_decision(decision: str) -> str:
    normalized = (decision or "").strip().lower()
    if normalized not in {"approve", "reject"}:
        raise ValueError("decision inválida: use approve|reject")
    return normalized


def _approval_preview(tool_name: str, details: Dict[str, Any]) -> Dict[str, Any]:
    risk_level = str(details.get("risk_level") or "high").strip().lower()
    if tool_name == "desktop_shell_run":
        return {
            "action_type": "shell",
            "command": str(details.get("command") or ""),
            "risk_level": risk_level,
            "required_gate": str(details.get("required_gate") or "confirm"),
        }
    if tool_name == "desktop_fs_delete":
        return {
            "action_type": "fs_delete",
            "target": str(details.get("path") or details.get("target") or ""),
            "risk_level": risk_level or "high",
            "required_gate": "confirm",
        }
    if tool_name == "desktop_fs_move":
        return {
            "action_type": "fs_move",
            "source": str(details.get("source") or ""),
            "destination": str(details.get("destination") or ""),
            "risk_level": risk_level or "high",
            "required_gate": "confirm",
        }
    return {
        "action_type": "unknown",
        "risk_level": risk_level or "high",
        "required_gate": "confirm",
    }


def list_pending_approvals(
    store: StructuredMemoryStore,
    *,
    session_id: str = "",
    limit: int = 100,
) -> Dict[str, Any]:
    sid = (session_id or "").strip()
    rows = store.query_memories(layer="training", status="active", limit=max(limit * 20, 2000))
    items: List[Dict[str, Any]] = []
    for row in rows:
        content = row.content if isinstance(row.content, dict) else {}
        if content.get("timeline_kind") != "desktop_step":
            continue
        if str(content.get("status") or "").strip().lower() != "awaiting_confirmation":
            continue
        if sid and str(content.get("session_id") or "").strip() != sid:
            continue
        details = content.get("details", {}) if isinstance(content.get("details"), dict) else {}
        tool_name = str(content.get("tool_name") or "").strip()
        items.append(
            {
                "approval_id": str(row.id),
                "session_id": content.get("session_id"),
                "step_id": content.get("step_id"),
                "tool_name": tool_name,
                "executor_device": content.get("executor_device"),
                "execution_mode": content.get("execution_mode"),
                "status": content.get("status"),
                "created_at": row.created_at.isoformat(),
                "updated_at": row.updated_at.isoformat(),
                "details": details,
                "evidence_refs": content.get("evidence_refs", []),
                "preview": _approval_preview(tool_name, details),
            }
        )
    items.sort(key=lambda item: str(item.get("created_at") or ""))
    return {"ok": True, "count": len(items[:limit]), "items": items[:limit]}


def _apply_approved_action(content: Dict[str, Any], toolkit: DesktopExecutorToolkit) -> Dict[str, Any]:
    tool_name = str(content.get("tool_name") or "").strip()
    details = content.get("details", {}) if isinstance(content.get("details"), dict) else {}
    session_id = str(content.get("session_id") or "").strip()

    if tool_name == "desktop_shell_run":
        command = str(details.get("command") or "").strip()
        if not command:
            raise ValueError("approval pendente sem command para desktop_shell_run")
        timeout_seconds = int(details.get("timeout_seconds") or 30)
        cwd = str(details.get("cwd") or "")
        requested_mode = str(details.get("requested_mode") or "auto")
        return toolkit.desktop_shell_run(
            command=command,
            timeout_seconds=timeout_seconds,
            approved=True,
            cwd=cwd,
            mode=requested_mode,
            session_id=session_id,
        )

    if tool_name == "desktop_fs_delete":
        file_path = str(details.get("path") or details.get("target") or "").strip()
        if not file_path:
            raise ValueError("approval pendente sem path para desktop_fs_delete")
        return toolkit.desktop_fs_delete(
            file_path=file_path,
            approved=True,
            session_id=session_id,
        )

    if tool_name == "desktop_fs_move":
        source_path = str(details.get("source") or "").strip()
        destination_path = str(details.get("destination") or "").strip()
        if not source_path or not destination_path:
            raise ValueError("approval pendente sem source/destination para desktop_fs_move")
        return toolkit.desktop_fs_move(
            source_path=source_path,
            destination_path=destination_path,
            approved=True,
            session_id=session_id,
        )

    raise ValueError(f"tool pendente não suportada para approve automático: {tool_name or 'unknown'}")


def _decision_response_message(
    *,
    decision: str,
    tool_name: str,
    details: Dict[str, Any],
    execution_result: Dict[str, Any] | None,
) -> str:
    if decision == "reject":
        return f"Aprovação rejeitada para `{tool_name or 'ação'}`."
    if execution_result is None:
        return f"Aprovação concluída para `{tool_name or 'ação'}`."

    status = str(execution_result.get("status") or "").strip().lower()
    if tool_name == "desktop_fs_delete":
        target = str(details.get("path") or details.get("target") or "").strip()
        if status == "completed":
            return f"Arquivo deletado com sucesso: `{target}`."
        if status == "missing":
            return f"Aprovação aplicada, mas o arquivo não existe: `{target}`."
        return f"Aprovação aplicada em `{target}` com status `{status or 'unknown'}`."

    if tool_name == "desktop_fs_move":
        source = str(details.get("source") or "").strip()
        destination = str(details.get("destination") or "").strip()
        if status == "completed":
            return f"Arquivo movido com sucesso: `{source}` -> `{destination}`."
        return f"Aprovação aplicada para mover `{source}` -> `{destination}` com status `{status or 'unknown'}`."

    if tool_name == "desktop_shell_run":
        command = str(details.get("command") or "").strip()
        if status == "completed":
            return f"Comando executado com sucesso: `{command}`."
        if status == "failed":
            return f"Comando executado com falha: `{command}`."
        if status == "timeout":
            return f"Comando excedeu timeout: `{command}`."
        return f"Aprovação aplicada para comando `{command}` com status `{status or 'unknown'}`."

    return f"Aprovação aplicada para `{tool_name or 'ação'}` com status `{status or 'unknown'}`."


def resolve_pending_approval(
    store: StructuredMemoryStore,
    toolkit: DesktopExecutorToolkit,
    *,
    approval_id: str,
    decision: str,
    reason: str = "",
    resolved_by: str = "ui",
) -> Dict[str, Any]:
    target = store.get_memory_by_id((approval_id or "").strip())
    if target is None:
        raise ValueError("approval_id não encontrado")
    if target.layer != "training":
        raise ValueError("approval_id inválido: layer não suportada")
    if target.status != "active":
        raise ValueError(f"approval_id inválido: status atual={target.status}")

    content = _timeline_content(target)
    current_status = str(content.get("status") or "").strip().lower()
    if current_status != "awaiting_confirmation":
        raise ValueError(f"approval_id já resolvido (status={current_status or 'unknown'})")

    normalized_decision = _normalize_decision(decision)
    details = content.get("details", {}) if isinstance(content.get("details"), dict) else {}
    updated_details = dict(details)
    updated_details["approval_decision"] = normalized_decision
    updated_details["resolved_by"] = (resolved_by or "ui").strip() or "ui"
    updated_details["resolved_at"] = datetime.now(timezone.utc).isoformat()
    if reason.strip():
        updated_details["approval_reason"] = reason.strip()

    execution_result: Dict[str, Any] | None = None
    tool_name = str(content.get("tool_name") or "").strip()
    if normalized_decision == "approve":
        execution_result = _apply_approved_action(content, toolkit)
        updated_details["execution_status"] = execution_result.get("status")
        updated_details["execution_ok"] = bool(execution_result.get("ok"))

    replacement = dict(content)
    resolved_status = "approved" if normalized_decision == "approve" else "rejected"
    if normalized_decision == "approve" and execution_result is not None:
        execution_status = str(execution_result.get("status") or "").strip().lower()
        if execution_status == "completed":
            resolved_status = "completed"
        elif execution_status in {"failed", "timeout", "blocked", "unavailable"}:
            resolved_status = "failed"
    replacement["status"] = resolved_status
    replacement["details"] = updated_details

    updated = store.supersede_memory(
        memory_id=str(target.id),
        content=replacement,
        reason=f"approval {normalized_decision}",
        source="tool",
        confidence=0.98,
        tags=list(target.tags) + [f"approval:{normalized_decision}"],
        relations=list(target.relations),
        evidence_refs=list(target.evidence_refs),
    )

    response_message = _decision_response_message(
        decision=normalized_decision,
        tool_name=tool_name,
        details=details,
        execution_result=execution_result,
    )

    return {
        "ok": True,
        "approval_id": str(target.id),
        "session_id": str(content.get("session_id") or "").strip(),
        "decision": normalized_decision,
        "status": replacement["status"],
        "resume": {
            "resumed": normalized_decision == "approve",
            "execution_status": execution_result.get("status") if execution_result else None,
        },
        "tool_name": tool_name,
        "assistant_message": response_message,
        "response_message": response_message,
        "record": updated.record.model_dump(mode="json"),
        "execution_result": execution_result,
    }
