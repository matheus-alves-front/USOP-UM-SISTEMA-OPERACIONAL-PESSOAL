from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from src.memory import StructuredMemoryStore


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _timeline_entries_for_session(store: StructuredMemoryStore, session_id: str, limit: int = 500) -> List[Dict[str, Any]]:
    sid = (session_id or "").strip()
    if not sid:
        return []
    rows = store.query_memories(layer="training", status="active", limit=max(10, min(limit, 2000)))
    out: List[Dict[str, Any]] = []
    for row in rows:
        content = row.content if isinstance(row.content, dict) else {}
        if content.get("timeline_kind") != "desktop_step":
            continue
        if str(content.get("session_id", "")).strip() != sid:
            continue
        out.append(
            {
                "memory_id": str(row.id),
                "step_id": content.get("step_id"),
                "tool_name": content.get("tool_name"),
                "executor_device": content.get("executor_device"),
                "status": content.get("status"),
                "execution_mode": content.get("execution_mode"),
                "started_at": content.get("started_at"),
                "finished_at": content.get("finished_at"),
                "evidence_refs": content.get("evidence_refs", []),
                "details": content.get("details", {}),
                "created_at": row.created_at.isoformat(),
                "updated_at": row.updated_at.isoformat(),
            }
        )
    out.sort(key=lambda item: str(item.get("started_at") or item.get("created_at") or ""))
    return out


def session_timeline_payload(store: StructuredMemoryStore, session_id: str, limit: int = 500) -> Dict[str, Any]:
    items = _timeline_entries_for_session(store=store, session_id=session_id, limit=limit)
    return {"session_id": session_id, "count": len(items), "items": items}


def _evidence_refs_from_item(item: Dict[str, Any]) -> List[str]:
    refs = item.get("evidence_refs", [])
    if not isinstance(refs, list):
        return []
    out: List[str] = []
    for ref in refs:
        if isinstance(ref, str):
            value = ref.strip()
            if value:
                out.append(value)
            continue
        if isinstance(ref, dict):
            value = str(ref.get("ref") or "").strip()
            if value:
                out.append(value)
    return out


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _build_audit_report(payload: Dict[str, Any]) -> Dict[str, Any]:
    items = payload.get("items", []) if isinstance(payload.get("items"), list) else []
    status_counts: Dict[str, int] = {}
    tool_counts: Dict[str, int] = {}
    approvals: List[Dict[str, Any]] = []
    evidence_entries: List[Dict[str, Any]] = []

    for item in items:
        status = str(item.get("status") or "unknown").strip().lower() or "unknown"
        status_counts[status] = status_counts.get(status, 0) + 1

        tool_name = str(item.get("tool_name") or "unknown").strip() or "unknown"
        tool_counts[tool_name] = tool_counts.get(tool_name, 0) + 1

        details = item.get("details", {}) if isinstance(item.get("details"), dict) else {}
        if details.get("approval_decision"):
            approvals.append(
                {
                    "memory_id": item.get("memory_id"),
                    "step_id": item.get("step_id"),
                    "tool_name": tool_name,
                    "decision": details.get("approval_decision"),
                    "resolved_at": details.get("resolved_at"),
                    "resolved_by": details.get("resolved_by"),
                }
            )

        for ref in _evidence_refs_from_item(item):
            evidence_path = Path(ref).expanduser()
            exists = evidence_path.exists() and evidence_path.is_file()
            evidence_entries.append(
                {
                    "ref": ref,
                    "exists": bool(exists),
                    "sha256": _sha256_file(evidence_path) if exists else None,
                    "size_bytes": evidence_path.stat().st_size if exists else None,
                }
            )

    return {
        "profile": "phase8_audit_v1",
        "generated_at": _utc_iso(),
        "status_counts": status_counts,
        "tool_counts": tool_counts,
        "approvals": approvals,
        "evidence_integrity": evidence_entries,
    }


def export_session_timeline(
    store: StructuredMemoryStore,
    *,
    session_id: str,
    export_format: str,
    output_dir: Path,
) -> Dict[str, Any]:
    sid = (session_id or "").strip()
    if not sid:
        raise ValueError("session_id é obrigatório")
    fmt = (export_format or "json").strip().lower()
    if fmt not in {"json", "md"}:
        raise ValueError("export_format inválido: use json|md")

    payload = session_timeline_payload(store=store, session_id=sid, limit=2000)
    audit = _build_audit_report(payload)
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = output_dir / f"{sid}-timeline-{ts}.{fmt}"

    if fmt == "json":
        export_payload = dict(payload)
        export_payload["audit"] = audit
        path.write_text(json.dumps(export_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        lines = [
            f"# Session Timeline: `{sid}`",
            "",
            f"- Exported at: `{_utc_iso()}`",
            f"- Items: `{payload['count']}`",
            f"- Audit profile: `{audit['profile']}`",
            "",
            "| step_id | tool | executor | status | mode | evidence |",
            "|---|---|---|---|---|---|",
        ]
        for item in payload["items"]:
            evidence = item.get("evidence_refs", [])
            ev_text = ", ".join(str(ref) for ref in evidence[:3]) if evidence else "-"
            lines.append(
                "| {step} | {tool} | {exec} | {status} | {mode} | {ev} |".format(
                    step=item.get("step_id") or "-",
                    tool=item.get("tool_name") or "-",
                    exec=item.get("executor_device") or "-",
                    status=item.get("status") or "-",
                    mode=item.get("execution_mode") or "-",
                    ev=ev_text.replace("|", "/"),
                )
            )
        lines.extend(["", "## Audit Summary", "", "### Status Counts"])
        for status, count in sorted((audit.get("status_counts") or {}).items()):
            lines.append(f"- `{status}`: {count}")

        lines.extend(["", "### Tool Counts"])
        for tool_name, count in sorted((audit.get("tool_counts") or {}).items()):
            lines.append(f"- `{tool_name}`: {count}")

        lines.extend(["", "### Approvals"])
        approvals = audit.get("approvals", [])
        if approvals:
            for item in approvals:
                lines.append(
                    "- step `{step}` tool `{tool}` decision `{decision}` by `{by}` at `{at}`".format(
                        step=item.get("step_id") or "-",
                        tool=item.get("tool_name") or "-",
                        decision=item.get("decision") or "-",
                        by=item.get("resolved_by") or "-",
                        at=item.get("resolved_at") or "-",
                    )
                )
        else:
            lines.append("- none")

        lines.extend(["", "### Evidence Integrity"])
        integrity = audit.get("evidence_integrity", [])
        if integrity:
            for item in integrity:
                lines.append(
                    "- `{ref}` exists={exists} sha256={sha} size={size}".format(
                        ref=item.get("ref") or "-",
                        exists=item.get("exists"),
                        sha=item.get("sha256") or "-",
                        size=item.get("size_bytes") if item.get("size_bytes") is not None else "-",
                    )
                )
        else:
            lines.append("- none")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "session_id": sid,
        "export_format": fmt,
        "export_path": str(path.resolve()),
        "count": payload["count"],
        "audit_profile": audit.get("profile"),
    }
