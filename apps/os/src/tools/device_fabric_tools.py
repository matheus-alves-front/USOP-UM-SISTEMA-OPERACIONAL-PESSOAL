from __future__ import annotations

import base64
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from agno.tools.toolkit import Toolkit

from src.device_fabric import route_steps
from src.memory import StructuredMemoryStore


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slug(value: str, fallback: str = "item") -> str:
    raw = (value or "").strip().lower()
    cleaned = re.sub(r"[^a-z0-9]+", ".", raw).strip(".")
    return cleaned or fallback


def _parse_csv(raw: str) -> List[str]:
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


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


def _normalize_device_type(value: str) -> str:
    normalized = (value or "").strip().lower()
    if normalized in {"desktop", "mobile"}:
        return normalized
    return "desktop"


def _normalize_online_state(value: str) -> str:
    normalized = (value or "").strip().lower()
    if normalized in {"online", "offline"}:
        return normalized
    return "online"


def _public_base_url() -> str:
    base = (
        os.getenv("AGENT_OS_PUBLIC_BASE_URL", "").strip()
        or os.getenv("AGENT_OS_BASE_URL", "").strip()
        or "http://localhost:8000"
    )
    return base.rstrip("/")


class DeviceFabricToolkit(Toolkit):
    def __init__(self, store: StructuredMemoryStore, runtime_dir: Path):
        self.store = store
        self.runtime_dir = runtime_dir
        self.bridge_outgoing_dir = self.runtime_dir / "device_bridge" / "outgoing"
        self.bridge_uploads_dir = self.runtime_dir / "device_bridge" / "uploads"
        self.bridge_outgoing_dir.mkdir(parents=True, exist_ok=True)
        self.bridge_uploads_dir.mkdir(parents=True, exist_ok=True)
        super().__init__(
            name="device_fabric_toolkit",
            tools=[
                self.device_register,
                self.device_heartbeat,
                self.device_list,
                self.routing_rule_register,
                self.routing_rule_list,
                self.execution_route_preview,
                self.devicehub_submit_job,
                self.devicehub_poll_jobs,
                self.devicehub_complete_job,
                self.devicehub_get_job,
                self.desktop_fs_read_file,
                self.desktop_send_file_to_mobile,
                self.mobile_upload_file_to_desktop,
                self.mobile_call_start,
                self.mobile_open_app,
                self.mobile_send_notification,
            ],
        )

    def _upsert_record(
        self,
        *,
        layer: str,
        memory_type: str,
        content: Dict[str, Any],
        tags: List[str],
        reason: str,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        current = self.store.get_latest_active(layer=layer, memory_type=memory_type)
        if current is None:
            created = self.store.create_memory(
                layer=layer,
                type=memory_type,
                content=content,
                source="tool",
                confidence=0.95,
                tags=tags,
                status="active",
                idempotency_key=idempotency_key,
            )
            payload = created.model_dump(mode="json")
            payload["operation"] = "created"
            return payload

        if isinstance(current.content, dict) and json.dumps(current.content, sort_keys=True) == json.dumps(
            content, sort_keys=True
        ):
            return {
                "operation": "unchanged",
                "record": current.model_dump(mode="json"),
            }

        updated = self.store.supersede_memory(
            memory_id=str(current.id),
            content=content,
            reason=reason,
            source="tool",
            confidence=0.95,
            tags=tags,
            idempotency_key=idempotency_key,
        )
        payload = updated.model_dump(mode="json")
        payload["operation"] = "updated"
        return payload

    def _latest_device(self, device_id: str) -> Optional[Dict[str, Any]]:
        if not (device_id or "").strip():
            return None
        memory_type = f"device.{_slug(device_id, 'device')}"
        row = self.store.get_latest_active(layer="devices", memory_type=memory_type)
        return row.model_dump(mode="json") if row is not None else None

    def _choose_mobile_device(self, mobile_device_id: str = "") -> Optional[Dict[str, Any]]:
        requested = (mobile_device_id or "").strip()
        devices = self.device_list(include_offline=True, limit=500)
        items = devices.get("items", []) if isinstance(devices.get("items"), list) else []
        if requested:
            for item in items:
                if str(item.get("device_id", "")).strip() == requested:
                    return item
            return None

        online_mobile = [
            item
            for item in items
            if str(item.get("type", "")).strip().lower() == "mobile"
            and str(item.get("online_state", "")).strip().lower() == "online"
        ]
        if online_mobile:
            online_mobile.sort(key=lambda item: (not bool(item.get("trusted", False)), str(item.get("device_id", ""))))
            return online_mobile[0]
        return None

    def _enqueue_mobile_action(
        self,
        *,
        action: str,
        payload: Dict[str, Any],
        mobile_device_id: str = "",
        job_id: str = "",
        timeout_seconds: int = 120,
        approval_token: str = "",
    ) -> Dict[str, Any]:
        selected = self._choose_mobile_device(mobile_device_id)
        normalized_action = (action or "").strip().lower()
        resolved_job_id = (job_id or f"mobile-{normalized_action}-{int(datetime.now().timestamp())}").strip()
        steps = [
            {
                "step": normalized_action,
                "action": normalized_action,
                "required_capability": "mobile.call.start"
                if normalized_action == "start_call"
                else (
                    "mobile.app.open"
                    if normalized_action == "open_app"
                    else ("mobile.notification.send" if normalized_action == "send_notification" else "mobile.general")
                ),
            }
        ]
        selected_online = bool(selected) and str(selected.get("online_state", "")).strip().lower() == "online"
        target_device_id = (
            str(selected.get("device_id", "")).strip()
            if selected
            else (mobile_device_id.strip() if (mobile_device_id or "").strip() else "")
        )
        job = self.devicehub_submit_job(
            job_id=resolved_job_id,
            target_executor="mobile",
            target_device_id=target_device_id,
            steps_json=json.dumps(steps),
            payload_json=json.dumps(payload),
            approval_token=approval_token,
            timeout_seconds=timeout_seconds,
        )
        if not selected_online:
            return {
                "ok": False,
                "status": "pending",
                "fallback": "pending",
                "message": "Executor mobile indisponível (offline ou não registrado).",
                "job_id": resolved_job_id,
                "mobile_device_id": target_device_id or None,
                "job": job,
                "next_action": "Registre/ative um device mobile e faça retry/poll do mesmo job_id.",
            }

        return {
            "ok": True,
            "status": "queued",
            "job_id": resolved_job_id,
            "mobile_device_id": target_device_id,
            "job": job,
            "event_log": [{"event": "queued", "action": normalized_action, "at": _utc_iso()}],
        }

    def _allowed_roots(self, allowed_roots_csv: str) -> List[Path]:
        merged = _parse_csv(allowed_roots_csv)
        if not merged:
            from_env = _parse_csv(os.getenv("DESKTOP_FS_ALLOWED_ROOTS", ""))
            merged = from_env
        if not merged:
            project_root = Path(__file__).resolve().parents[4]
            merged = [str(project_root), "/tmp"]
        roots: List[Path] = []
        for item in merged:
            try:
                roots.append(Path(item).expanduser().resolve())
            except Exception:
                continue
        return roots

    def _resolve_allowed_path(self, file_path: str, allowed_roots_csv: str) -> Path:
        candidate = Path(file_path).expanduser().resolve()
        roots = self._allowed_roots(allowed_roots_csv)
        for root in roots:
            try:
                candidate.relative_to(root)
                return candidate
            except Exception:
                continue
        raise ValueError("file_path fora de roots permitidas (DESKTOP_FS_ALLOWED_ROOTS).")

    def device_register(
        self,
        device_id: str,
        device_type: str,
        online_state: str = "online",
        trusted: bool = True,
        executor_endpoint: str = "",
        supported_capabilities_csv: str = "",
        executors_csv: str = "",
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Registra/atualiza um device no registry persistido."""
        if not (device_id or "").strip():
            raise ValueError("device_id é obrigatório")
        content = {
            "device_id": device_id.strip(),
            "type": _normalize_device_type(device_type),
            "online_state": _normalize_online_state(online_state),
            "trusted": bool(trusted),
            "executor_endpoint": (executor_endpoint or "").strip() or None,
            "supported_capabilities": _parse_csv(supported_capabilities_csv),
            "executors": _parse_csv(executors_csv),
            "last_seen_at": _utc_iso(),
            "status": "active",
        }
        return self._upsert_record(
            layer="devices",
            memory_type=f"device.{_slug(device_id, 'device')}",
            content=content,
            tags=sorted({"devices", f"type:{content['type']}", f"online:{content['online_state']}"}),
            reason="Device registry updated.",
            idempotency_key=idempotency_key,
        )

    def device_heartbeat(
        self,
        device_id: str,
        online_state: str = "online",
        executor_endpoint: str = "",
        supported_capabilities_csv: str = "",
        executors_csv: str = "",
        heartbeat_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Atualiza presença do device (heartbeat)."""
        if not (device_id or "").strip():
            raise ValueError("device_id é obrigatório")
        previous = self._latest_device(device_id) or {}
        previous_content = previous.get("content", {}) if isinstance(previous.get("content"), dict) else {}
        inferred_type = str(previous_content.get("type", "")).strip() or (
            "mobile" if "mobile" in device_id.lower() else "desktop"
        )
        content = {
            "device_id": device_id.strip(),
            "type": _normalize_device_type(inferred_type),
            "online_state": _normalize_online_state(online_state),
            "trusted": bool(previous_content.get("trusted", True)),
            "executor_endpoint": (executor_endpoint or "").strip() or previous_content.get("executor_endpoint"),
            "supported_capabilities": _parse_csv(supported_capabilities_csv)
            or previous_content.get("supported_capabilities", []),
            "executors": _parse_csv(executors_csv) or previous_content.get("executors", []),
            "last_seen_at": _utc_iso(),
            "status": "active",
        }
        return self._upsert_record(
            layer="devices",
            memory_type=f"device.{_slug(device_id, 'device')}",
            content=content,
            tags=sorted({"devices", f"type:{content['type']}", f"online:{content['online_state']}", "heartbeat"}),
            reason="Device heartbeat updated.",
            idempotency_key=heartbeat_id,
        )

    def device_list(self, include_offline: bool = True, limit: int = 200) -> Dict[str, Any]:
        """Lista devices do registry para roteamento cross-device."""
        rows = self.store.query_memories(layer="devices", status="active", limit=max(1, min(limit, 500)))
        items: List[Dict[str, Any]] = []
        for row in rows:
            content = row.content if isinstance(row.content, dict) else {}
            device_id = str(content.get("device_id", "")).strip()
            if not device_id:
                continue
            online_state = _normalize_online_state(str(content.get("online_state", "offline")))
            if not include_offline and online_state != "online":
                continue
            items.append(
                {
                    "memory_id": str(row.id),
                    "device_id": device_id,
                    "type": _normalize_device_type(str(content.get("type", "desktop"))),
                    "online_state": online_state,
                    "trusted": bool(content.get("trusted", False)),
                    "executor_endpoint": content.get("executor_endpoint"),
                    "supported_capabilities": content.get("supported_capabilities", []),
                    "executors": content.get("executors", []),
                    "last_seen_at": content.get("last_seen_at"),
                    "updated_at": row.updated_at.isoformat(),
                }
            )
        items.sort(key=lambda item: item["device_id"])
        return {"count": len(items), "items": items}

    def routing_rule_register(
        self,
        rule_id: str,
        capability_pattern: str = "*",
        preferred_executor: str = "any",
        fallback_executor: str = "pending",
        require_online: bool = True,
        risk_level_max: str = "critical",
        priority: int = 100,
        enabled: bool = True,
        conditions_json: str = "{}",
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Registra/atualiza regra de roteamento por capability."""
        if not (rule_id or "").strip():
            raise ValueError("rule_id é obrigatório")
        content = {
            "rule_id": rule_id.strip(),
            "capability_pattern": (capability_pattern or "*").strip() or "*",
            "preferred_executor": (preferred_executor or "any").strip().lower(),
            "fallback_executor": (fallback_executor or "pending").strip().lower(),
            "require_online": bool(require_online),
            "risk_level_max": (risk_level_max or "critical").strip().lower(),
            "priority": int(priority),
            "enabled": bool(enabled),
            "conditions": _parse_json_dict(conditions_json, "conditions_json"),
            "status": "active" if enabled else "pending",
        }
        return self._upsert_record(
            layer="routing_rules",
            memory_type=f"routing_rule.{_slug(rule_id, 'rule')}",
            content=content,
            tags=sorted({"routing_rules", f"priority:{content['priority']}", f"enabled:{enabled}"}),
            reason="Routing rule updated.",
            idempotency_key=idempotency_key,
        )

    def routing_rule_list(self, only_enabled: bool = True, limit: int = 200) -> Dict[str, Any]:
        """Lista regras de roteamento consultáveis pelo router."""
        rows = self.store.query_memories(layer="routing_rules", status="active", limit=max(1, min(limit, 500)))
        items: List[Dict[str, Any]] = []
        for row in rows:
            content = row.content if isinstance(row.content, dict) else {}
            if only_enabled and content.get("enabled") is False:
                continue
            items.append(
                {
                    "memory_id": str(row.id),
                    "rule_id": content.get("rule_id", row.type),
                    "capability_pattern": content.get("capability_pattern", "*"),
                    "preferred_executor": content.get("preferred_executor", "any"),
                    "fallback_executor": content.get("fallback_executor", "pending"),
                    "require_online": bool(content.get("require_online", True)),
                    "risk_level_max": content.get("risk_level_max", "critical"),
                    "priority": int(content.get("priority", 100) or 100),
                    "enabled": bool(content.get("enabled", True)),
                    "updated_at": row.updated_at.isoformat(),
                }
            )
        items.sort(key=lambda item: (int(item["priority"]), str(item["rule_id"])))
        return {"count": len(items), "items": items}

    def execution_route_preview(
        self,
        required_capabilities_csv: str,
        listening_device: str = "desktop",
        risk_level: str = "medium",
    ) -> Dict[str, Any]:
        """Pré-visualiza roteamento por step usando Device Registry + Routing Rules."""
        capabilities = _parse_csv(required_capabilities_csv)
        if not capabilities:
            return {"ok": False, "message": "required_capabilities_csv é obrigatório."}
        steps = [
            {"step_id": f"s{i+1}", "name": f"step_{i+1}", "required_capability": capability}
            for i, capability in enumerate(capabilities)
        ]
        routed = route_steps(
            store=self.store,
            steps=steps,
            listening_device=listening_device,
            risk_level=risk_level,
        )
        pending = [item for item in routed.get("steps", []) if item.get("route_status") != "routed"]
        return {
            "ok": True,
            "default_executor": routed.get("default_executor"),
            "pending_count": len(pending),
            "steps": routed.get("steps", []),
            "devices_seen": routed.get("devices_seen", []),
            "rules_seen": routed.get("rules_seen", []),
        }

    def _upsert_job(self, memory_type: str, content: Dict[str, Any], reason: str, idempotency_key: Optional[str]) -> Dict[str, Any]:
        return self._upsert_record(
            layer="training",
            memory_type=memory_type,
            content=content,
            tags=sorted(
                {
                    "device_hub",
                    "job",
                    f"status:{content.get('status', 'queued')}",
                    f"executor:{content.get('target_executor', 'any')}",
                }
            ),
            reason=reason,
            idempotency_key=idempotency_key,
        )

    def devicehub_submit_job(
        self,
        job_id: str,
        target_executor: str = "mobile",
        target_device_id: str = "",
        steps_json: str = "[]",
        payload_json: str = "{}",
        approval_token: str = "",
        deadline_iso: str = "",
        timeout_seconds: int = 120,
    ) -> Dict[str, Any]:
        """Submete job cross-device no DeviceHub com idempotência por job_id."""
        if not (job_id or "").strip():
            raise ValueError("job_id é obrigatório")
        memory_type = f"device_job.{_slug(job_id, 'job')}"
        existing = self.store.get_latest_active(layer="training", memory_type=memory_type)
        if existing is not None:
            return {
                "operation": "dedup",
                "record": existing.model_dump(mode="json"),
            }
        now = _utc_iso()
        content = {
            "job_kind": "device_hub_job",
            "job_id": job_id.strip(),
            "target_executor": (target_executor or "mobile").strip().lower(),
            "target_device_id": (target_device_id or "").strip() or None,
            "steps": _parse_json_list(steps_json, "steps_json"),
            "payload": _parse_json_dict(payload_json, "payload_json"),
            "approval_token": (approval_token or "").strip() or None,
            "deadline_iso": (deadline_iso or "").strip() or None,
            "timeout_seconds": int(timeout_seconds),
            "status": "queued",
            "submitted_at": now,
            "updated_at": now,
            "event_log": [{"event": "queued", "at": now}],
            "result_payload": None,
            "error": None,
            "screenshot_ref": None,
        }
        return self._upsert_job(
            memory_type=memory_type,
            content=content,
            reason="DeviceHub job submitted.",
            idempotency_key=f"device_job:{job_id}",
        )

    def devicehub_poll_jobs(
        self,
        device_id: str,
        executor_type: str = "",
        limit: int = 20,
    ) -> Dict[str, Any]:
        """Consulta jobs pendentes/in_progress para um device executor."""
        if not (device_id or "").strip():
            raise ValueError("device_id é obrigatório")
        rows = self.store.query_memories(layer="training", status="active", limit=max(20, min(limit * 10, 500)))
        target_executor = (executor_type or "").strip().lower()
        items: List[Dict[str, Any]] = []
        for row in rows:
            content = row.content if isinstance(row.content, dict) else {}
            if content.get("job_kind") != "device_hub_job":
                continue
            status = str(content.get("status", "queued")).strip().lower()
            if status not in {"queued", "in_progress"}:
                continue
            job_device = str(content.get("target_device_id") or "").strip()
            job_executor = str(content.get("target_executor") or "").strip().lower()
            if job_device and job_device != device_id:
                continue
            if target_executor and job_executor != target_executor:
                continue
            items.append(
                {
                    "memory_id": str(row.id),
                    "job_id": content.get("job_id"),
                    "status": status,
                    "target_executor": job_executor,
                    "target_device_id": content.get("target_device_id"),
                    "steps": content.get("steps", []),
                    "payload": content.get("payload", {}),
                    "deadline_iso": content.get("deadline_iso"),
                    "timeout_seconds": content.get("timeout_seconds"),
                    "updated_at": content.get("updated_at"),
                }
            )
        items.sort(key=lambda item: str(item.get("updated_at", "")))
        return {"count": len(items[:limit]), "items": items[:limit]}

    def devicehub_complete_job(
        self,
        job_id: str,
        final_status: str = "completed",
        result_payload_json: str = "{}",
        error: str = "",
        screenshot_ref: str = "",
        event_log_json: str = "[]",
    ) -> Dict[str, Any]:
        """Conclui/atualiza job de DeviceHub com evidências retornadas pelo executor."""
        if not (job_id or "").strip():
            raise ValueError("job_id é obrigatório")
        state = (final_status or "completed").strip().lower()
        if state not in {"in_progress", "completed", "failed", "cancelled"}:
            raise ValueError("final_status inválido: use in_progress|completed|failed|cancelled")
        memory_type = f"device_job.{_slug(job_id, 'job')}"
        current = self.store.get_latest_active(layer="training", memory_type=memory_type)
        if current is None:
            raise ValueError("job_id não encontrado no DeviceHub.")
        content = dict(current.content if isinstance(current.content, dict) else {})
        now = _utc_iso()
        event_log = content.get("event_log", [])
        if not isinstance(event_log, list):
            event_log = []
        additional_events = _parse_json_list(event_log_json, "event_log_json")
        event_log.extend(additional_events)
        event_log.append({"event": state, "at": now})
        content.update(
            {
                "status": state,
                "updated_at": now,
                "result_payload": _parse_json_dict(result_payload_json, "result_payload_json"),
                "error": (error or "").strip() or None,
                "screenshot_ref": (screenshot_ref or "").strip() or None,
                "event_log": event_log,
            }
        )
        return self._upsert_job(
            memory_type=memory_type,
            content=content,
            reason=f"DeviceHub job status atualizado para {state}.",
            idempotency_key=None,
        )

    def devicehub_get_job(self, job_id: str) -> Dict[str, Any]:
        """Consulta estado atual de um job do DeviceHub."""
        if not (job_id or "").strip():
            raise ValueError("job_id é obrigatório")
        memory_type = f"device_job.{_slug(job_id, 'job')}"
        current = self.store.get_latest_active(layer="training", memory_type=memory_type)
        if current is None:
            return {"ok": False, "message": "job_id não encontrado."}
        content = current.content if isinstance(current.content, dict) else {}
        return {
            "ok": True,
            "job_id": content.get("job_id"),
            "status": content.get("status"),
            "target_executor": content.get("target_executor"),
            "target_device_id": content.get("target_device_id"),
            "steps": content.get("steps", []),
            "payload": content.get("payload", {}),
            "event_log": content.get("event_log", []),
            "result_payload": content.get("result_payload"),
            "error": content.get("error"),
            "screenshot_ref": content.get("screenshot_ref"),
            "updated_at": content.get("updated_at"),
            "record": current.model_dump(mode="json"),
        }

    def desktop_fs_read_file(
        self,
        file_path: str,
        max_bytes: int = 65536,
        allowed_roots_csv: str = "",
    ) -> Dict[str, Any]:
        """Lê arquivo local do desktop com allowlist de roots."""
        resolved = self._resolve_allowed_path(file_path, allowed_roots_csv)
        if not resolved.exists():
            return {"ok": False, "message": f"Arquivo não encontrado: {resolved}"}
        if not resolved.is_file():
            return {"ok": False, "message": "file_path deve apontar para arquivo regular."}

        max_len = max(256, min(int(max_bytes), 2_000_000))
        with resolved.open("rb") as fh:
            raw = fh.read(max_len + 1)
        truncated = len(raw) > max_len
        raw = raw[:max_len]
        text = raw.decode("utf-8", errors="replace")
        return {
            "ok": True,
            "path": str(resolved),
            "bytes_read": len(raw),
            "truncated": truncated,
            "content_text": text,
            "evidence_ref": f"desktop.fs.read_file:{int(datetime.now().timestamp())}:{resolved.name}",
        }

    def desktop_send_file_to_mobile(
        self,
        file_path: str,
        mobile_device_id: str,
        transfer_id: str = "",
        allowed_roots_csv: str = "",
    ) -> Dict[str, Any]:
        """Prepara artefato de arquivo para envio ao mobile + cria job no DeviceHub."""
        if not (mobile_device_id or "").strip():
            raise ValueError("mobile_device_id é obrigatório")
        read = self.desktop_fs_read_file(file_path=file_path, allowed_roots_csv=allowed_roots_csv)
        if not read.get("ok"):
            return read
        resolved = Path(str(read["path"]))
        transfer = (transfer_id or f"transfer-{int(datetime.now().timestamp())}").strip()
        artifact_name = f"{_slug(transfer, 'transfer')}-{resolved.name}"
        target_path = (self.bridge_outgoing_dir / artifact_name).resolve()
        target_path.write_bytes(resolved.read_bytes())

        payload = {
            "artifact_path": str(target_path),
            "artifact_url": f"{_public_base_url()}/device-fabric/artifacts/{target_path.name}",
            "artifact_name": resolved.name,
            "bytes": target_path.stat().st_size,
        }
        job = self.devicehub_submit_job(
            job_id=transfer,
            target_executor="mobile",
            target_device_id=mobile_device_id,
            steps_json=json.dumps([{"step": "download_artifact", "artifact_path": str(target_path)}]),
            payload_json=json.dumps(payload),
        )
        return {
            "ok": True,
            "transfer_id": transfer,
            "artifact_path": str(target_path),
            "artifact_url": payload["artifact_url"],
            "mobile_device_id": mobile_device_id,
            "job": job,
            "evidence_ref": f"device_bridge.send:{transfer}",
        }

    def mobile_upload_file_to_desktop(
        self,
        mobile_device_id: str,
        file_name: str,
        content_base64: str = "",
        content_text: str = "",
        destination_subpath: str = "",
    ) -> Dict[str, Any]:
        """Recebe upload do mobile e salva em pasta controlada no desktop."""
        if not (mobile_device_id or "").strip():
            raise ValueError("mobile_device_id é obrigatório")
        if not (file_name or "").strip():
            raise ValueError("file_name é obrigatório")
        payload: bytes
        if (content_base64 or "").strip():
            payload = base64.b64decode(content_base64.encode("utf-8"), validate=False)
        else:
            payload = (content_text or "").encode("utf-8")

        safe_name = Path(file_name).name
        subpath = Path(destination_subpath.strip()) if destination_subpath.strip() else Path()
        if ".." in subpath.parts:
            raise ValueError("destination_subpath inválido.")
        target_dir = (self.bridge_uploads_dir / subpath).resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        target = (target_dir / safe_name).resolve()
        target.write_bytes(payload)

        return {
            "ok": True,
            "mobile_device_id": mobile_device_id,
            "saved_path": str(target),
            "bytes_written": len(payload),
            "evidence_ref": f"device_bridge.upload:{int(datetime.now().timestamp())}:{safe_name}",
        }

    def mobile_call_start(
        self,
        contact: str,
        mobile_device_id: str = "",
        call_id: str = "",
        timeout_seconds: int = 120,
        approval_token: str = "",
    ) -> Dict[str, Any]:
        """Enfileira ação de ligação para executor mobile (stub/poll)."""
        if not (contact or "").strip():
            raise ValueError("contact é obrigatório")
        return self._enqueue_mobile_action(
            action="start_call",
            payload={"contact": contact.strip()},
            mobile_device_id=mobile_device_id,
            job_id=call_id,
            timeout_seconds=timeout_seconds,
            approval_token=approval_token,
        )

    def mobile_open_app(
        self,
        app_package: str,
        mobile_device_id: str = "",
        job_id: str = "",
        timeout_seconds: int = 120,
    ) -> Dict[str, Any]:
        """Enfileira ação de abertura de app no executor mobile."""
        if not (app_package or "").strip():
            raise ValueError("app_package é obrigatório")
        return self._enqueue_mobile_action(
            action="open_app",
            payload={"app_package": app_package.strip()},
            mobile_device_id=mobile_device_id,
            job_id=job_id,
            timeout_seconds=timeout_seconds,
        )

    def mobile_send_notification(
        self,
        title: str,
        body: str,
        mobile_device_id: str = "",
        job_id: str = "",
        timeout_seconds: int = 120,
    ) -> Dict[str, Any]:
        """Enfileira notificação para executor mobile."""
        if not (title or "").strip():
            raise ValueError("title é obrigatório")
        return self._enqueue_mobile_action(
            action="send_notification",
            payload={"title": title.strip(), "body": (body or "").strip()},
            mobile_device_id=mobile_device_id,
            job_id=job_id,
            timeout_seconds=timeout_seconds,
        )
