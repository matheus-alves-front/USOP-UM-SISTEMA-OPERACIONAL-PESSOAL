from __future__ import annotations

import re
from typing import Any, Dict, List, Set, Tuple

from src.memory import StructuredMemoryStore
from src.session.timeline import session_timeline_payload


def _content_excerpt(content: Dict[str, Any], max_len: int = 220) -> str:
    text = ""
    if isinstance(content, dict):
        if isinstance(content.get("summary"), str):
            text = content.get("summary", "")
        elif isinstance(content.get("description"), str):
            text = content.get("description", "")
        elif isinstance(content.get("text"), str):
            text = content.get("text", "")
        else:
            text = str(content)
    if len(text) > max_len:
        return f"{text[: max_len - 1]}…"
    return text


def _record_capability_id(record: Any) -> str:
    content = record.content if isinstance(getattr(record, "content", None), dict) else {}
    raw = str(content.get("capability_id", "")).strip()
    if raw:
        return raw
    raw_type = str(getattr(record, "type", "")).strip()
    if raw_type.startswith("capability."):
        return raw_type[len("capability.") :]
    return raw_type


def _slug(value: str, fallback: str = "capability") -> str:
    raw = (value or "").strip().lower()
    cleaned = re.sub(r"[^a-z0-9]+", ".", raw).strip(".")
    return cleaned or fallback


def session_console_payload(store: StructuredMemoryStore, session_id: str, timeline_limit: int = 300) -> Dict[str, Any]:
    sid = (session_id or "").strip()
    if not sid:
        raise ValueError("session_id é obrigatório")

    timeline = session_timeline_payload(store=store, session_id=sid, limit=max(10, min(timeline_limit, 2000)))
    timeline_items = timeline.get("items", []) if isinstance(timeline.get("items"), list) else []

    rows = store.query_memories(layer="training", status="active", limit=500)
    jobs: List[Dict[str, Any]] = []
    for row in rows:
        content = row.content if isinstance(row.content, dict) else {}
        if content.get("job_kind") != "device_hub_job":
            continue
        payload = content.get("payload", {}) if isinstance(content.get("payload"), dict) else {}
        payload_session = str(payload.get("session_id") or "").strip()
        if payload_session and payload_session != sid:
            continue
        jobs.append(
            {
                "job_id": content.get("job_id"),
                "status": content.get("status"),
                "target_executor": content.get("target_executor"),
                "target_device_id": content.get("target_device_id"),
                "updated_at": content.get("updated_at"),
                "event_log": content.get("event_log", []),
                "screenshot_ref": content.get("screenshot_ref"),
                "error": content.get("error"),
            }
        )
    jobs.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)

    awaiting_confirmation = [
        item
        for item in timeline_items
        if str(item.get("status") or "").strip().lower() in {"awaiting_confirmation", "blocked"}
    ]
    evidence_count = 0
    for item in timeline_items:
        refs = item.get("evidence_refs", [])
        if isinstance(refs, list):
            evidence_count += len(refs)

    from .approvals import list_pending_approvals

    pending = list_pending_approvals(store, session_id=sid, limit=200)
    if int(pending.get("count", 0) or 0) == 0:
        fallback = list_pending_approvals(store, session_id="", limit=200)
        fallback_items = fallback.get("items", []) if isinstance(fallback.get("items"), list) else []
        placeholder_ids = {"", "unknown", "unique-session-id", "unique-session-id-123", "session-id", "session_id"}
        recovered = []
        for item in fallback_items:
            item_sid = str(item.get("session_id") or "").strip().lower()
            if item_sid in placeholder_ids:
                recovered.append(item)
        if recovered:
            pending = {"ok": True, "count": len(recovered), "items": recovered}

    return {
        "ok": True,
        "session_id": sid,
        "timeline": timeline,
        "jobs": jobs[:100],
        "pending_approvals": pending,
        "summary": {
            "timeline_steps": len(timeline_items),
            "jobs_count": len(jobs),
            "awaiting_confirmation_steps": len(awaiting_confirmation),
            "evidence_refs_count": evidence_count,
            "pending_approvals_count": pending.get("count", 0),
        },
    }


def devices_status_payload(store: StructuredMemoryStore, include_offline: bool = True, limit: int = 500) -> Dict[str, Any]:
    rows = store.query_memories(layer="devices", status="active", limit=max(1, min(limit, 2000)))
    items: List[Dict[str, Any]] = []
    for row in rows:
        content = row.content if isinstance(row.content, dict) else {}
        device_id = str(content.get("device_id") or "").strip()
        if not device_id:
            continue
        online_state = str(content.get("online_state") or "online").strip().lower()
        if not include_offline and online_state != "online":
            continue
        items.append(
            {
                "device_id": device_id,
                "type": str(content.get("type") or "desktop").strip().lower(),
                "online_state": online_state,
                "trusted": bool(content.get("trusted", True)),
                "executor_endpoint": content.get("executor_endpoint"),
                "executors": content.get("executors", []),
                "supported_capabilities": content.get("supported_capabilities", []),
                "last_seen_at": content.get("last_seen_at"),
                "updated_at": row.updated_at.isoformat(),
            }
        )

    deduped: Dict[str, Dict[str, Any]] = {}
    for item in items:
        deduped[item["device_id"]] = item
    final_items = sorted(
        deduped.values(),
        key=lambda item: (item.get("online_state") != "online", str(item.get("device_id") or "")),
    )[: max(1, min(limit, 500))]
    online = [item for item in final_items if str(item.get("online_state") or "") == "online"]
    return {
        "ok": True,
        "count": len(final_items),
        "online_count": len(online),
        "offline_count": len(final_items) - len(online),
        "items": final_items,
    }


def memory_graph_payload(
    store: StructuredMemoryStore,
    *,
    capability_id: str = "",
    limit: int = 600,
) -> Dict[str, Any]:
    rows = store.query_memories(status=None, limit=max(50, min(limit, 2000)))
    nodes: Dict[str, Dict[str, Any]] = {}
    edges: List[Dict[str, Any]] = []
    edge_keys: Set[Tuple[str, str, str]] = set()

    def add_node(node_id: str, payload: Dict[str, Any]) -> None:
        if not node_id:
            return
        existing = nodes.get(node_id)
        if existing is None:
            nodes[node_id] = payload
            return
        if payload.get("kind") == "memory":
            nodes[node_id] = payload

    def add_edge(source: str, target: str, relation_type: str) -> None:
        key = (source, target, relation_type)
        if not source or not target or key in edge_keys:
            return
        edge_keys.add(key)
        edges.append({"source": source, "target": target, "relation_type": relation_type})

    for row in rows:
        node_id = str(row.id)
        content = row.content if isinstance(row.content, dict) else {}
        add_node(
            node_id,
            {
                "id": node_id,
                "kind": "memory",
                "layer": row.layer,
                "type": row.type,
                "status": row.status,
                "version": row.version,
                "tags": row.tags,
                "updated_at": row.updated_at.isoformat(),
                "label": f"{row.layer}:{row.type}",
                "excerpt": _content_excerpt(content),
            },
        )
        if row.supersedes is not None:
            add_edge(node_id, str(row.supersedes), "supersedes")

        for relation in row.relations or []:
            if not isinstance(relation, dict):
                continue
            target = str(relation.get("target_id") or "").strip()
            relation_type = str(relation.get("relation_type") or "related_to").strip() or "related_to"
            if target:
                add_edge(node_id, target, relation_type)

        if row.layer == "capabilities":
            cap_id = _record_capability_id(row)
            required_tools = content.get("required_tools", [])
            if isinstance(required_tools, list):
                for tool_name in required_tools:
                    tool = str(tool_name or "").strip()
                    if not tool:
                        continue
                    tool_node_id = f"tool::{tool}"
                    add_node(
                        tool_node_id,
                        {
                            "id": tool_node_id,
                            "kind": "tool",
                            "label": tool,
                            "layer": "tool_map",
                            "type": "virtual_tool",
                            "status": "active",
                        },
                    )
                    add_edge(node_id, tool_node_id, "required_tool")

            smoke_ref = str(content.get("smoke_test_ref") or "").strip()
            if smoke_ref:
                smoke_node_id = f"smoke::{smoke_ref}"
                add_node(
                    smoke_node_id,
                    {
                        "id": smoke_node_id,
                        "kind": "smoke",
                        "label": smoke_ref,
                        "layer": "training",
                        "type": "virtual_smoke",
                        "status": "active",
                    },
                )
                add_edge(node_id, smoke_node_id, "smoke_test_ref")

            evidence_ref = str(content.get("evidence_ref") or "").strip()
            if evidence_ref:
                evidence_node_id = f"evidence::{evidence_ref}"
                add_node(
                    evidence_node_id,
                    {
                        "id": evidence_node_id,
                        "kind": "evidence",
                        "label": evidence_ref,
                        "layer": "training",
                        "type": "virtual_evidence",
                        "status": "active",
                    },
                )
                add_edge(node_id, evidence_node_id, "evidence_ref")

            if cap_id:
                cap_node_id = f"capability::{cap_id}"
                add_node(
                    cap_node_id,
                    {
                        "id": cap_node_id,
                        "kind": "capability",
                        "label": cap_id,
                        "layer": "capabilities",
                        "type": "virtual_capability",
                        "status": row.status,
                    },
                )
                add_edge(cap_node_id, node_id, "record")

    target_capability = (capability_id or "").strip()
    if target_capability:
        seed = f"capability::{target_capability}"
        if seed not in nodes:
            # Ensure focused capability appears even when outside the generic query window.
            direct = store.get_latest_active(layer="capabilities", memory_type=f"capability.{_slug(target_capability)}")
            if direct is None:
                cap_rows = store.query_memories(layer="capabilities", status=None, limit=2000)
                for row in cap_rows:
                    if _record_capability_id(row) == target_capability:
                        direct = row
                        break
            if direct is not None:
                direct_content = direct.content if isinstance(direct.content, dict) else {}
                direct_node_id = str(direct.id)
                add_node(
                    direct_node_id,
                    {
                        "id": direct_node_id,
                        "kind": "memory",
                        "layer": direct.layer,
                        "type": direct.type,
                        "status": direct.status,
                        "version": direct.version,
                        "tags": direct.tags,
                        "updated_at": direct.updated_at.isoformat(),
                        "label": f"{direct.layer}:{direct.type}",
                        "excerpt": _content_excerpt(direct_content),
                    },
                )
                add_node(
                    seed,
                    {
                        "id": seed,
                        "kind": "capability",
                        "label": target_capability,
                        "layer": "capabilities",
                        "type": "virtual_capability",
                        "status": direct.status,
                    },
                )
                add_edge(seed, direct_node_id, "record")

                required_tools = direct_content.get("required_tools", [])
                if isinstance(required_tools, list):
                    for tool_name in required_tools:
                        tool = str(tool_name or "").strip()
                        if not tool:
                            continue
                        tool_node_id = f"tool::{tool}"
                        add_node(
                            tool_node_id,
                            {
                                "id": tool_node_id,
                                "kind": "tool",
                                "label": tool,
                                "layer": "tool_map",
                                "type": "virtual_tool",
                                "status": "active",
                            },
                        )
                        add_edge(direct_node_id, tool_node_id, "required_tool")

                smoke_ref = str(direct_content.get("smoke_test_ref") or "").strip()
                if smoke_ref:
                    smoke_node_id = f"smoke::{smoke_ref}"
                    add_node(
                        smoke_node_id,
                        {
                            "id": smoke_node_id,
                            "kind": "smoke",
                            "label": smoke_ref,
                            "layer": "training",
                            "type": "virtual_smoke",
                            "status": "active",
                        },
                    )
                    add_edge(direct_node_id, smoke_node_id, "smoke_test_ref")

                evidence_ref = str(direct_content.get("evidence_ref") or "").strip()
                if evidence_ref:
                    evidence_node_id = f"evidence::{evidence_ref}"
                    add_node(
                        evidence_node_id,
                        {
                            "id": evidence_node_id,
                            "kind": "evidence",
                            "label": evidence_ref,
                            "layer": "training",
                            "type": "virtual_evidence",
                            "status": "active",
                        },
                    )
                    add_edge(direct_node_id, evidence_node_id, "evidence_ref")

        related: Set[str] = {seed}
        for edge in edges:
            if edge["source"] == seed:
                related.add(edge["target"])
            if edge["target"] == seed:
                related.add(edge["source"])
        for edge in list(edges):
            if edge["source"] in related:
                related.add(edge["target"])
            if edge["target"] in related:
                related.add(edge["source"])

        nodes = {key: value for key, value in nodes.items() if key in related}
        edges = [edge for edge in edges if edge["source"] in nodes and edge["target"] in nodes]

    return {
        "ok": True,
        "capability_focus": target_capability or None,
        "count_nodes": len(nodes),
        "count_edges": len(edges),
        "nodes": sorted(nodes.values(), key=lambda item: str(item.get("id") or "")),
        "edges": edges,
    }
