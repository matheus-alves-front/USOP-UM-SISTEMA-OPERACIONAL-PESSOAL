from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _protocol_dir() -> Path:
    return _repo_root() / "packages" / "protocol"


def _read_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def protocol_contracts_payload(contract_id: str = "") -> Dict[str, Any]:
    protocol_dir = _protocol_dir()
    manifest_path = protocol_dir / "contracts" / "manifest.json"
    if not manifest_path.exists():
        return {
            "ok": False,
            "error": "manifest_not_found",
            "manifest_path": str(manifest_path),
        }

    manifest = _read_json(manifest_path)
    entries = manifest.get("contracts", []) if isinstance(manifest.get("contracts"), list) else []
    selected_id = str(contract_id or "").strip()

    normalized_entries: List[Dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        item_id = str(entry.get("id") or "").strip()
        item_path = str(entry.get("path") or "").strip()
        normalized_entries.append({"id": item_id, "path": item_path})

    if not selected_id:
        return {
            "ok": True,
            "package": "@jarvis/protocol",
            "version": str(manifest.get("version") or "unknown"),
            "manifest_path": str(manifest_path),
            "contracts": normalized_entries,
            "count": len(normalized_entries),
        }

    selected = next((item for item in normalized_entries if item.get("id") == selected_id), None)
    if selected is None:
        return {
            "ok": False,
            "error": "contract_not_found",
            "requested_contract_id": selected_id,
            "available_contracts": [item.get("id") for item in normalized_entries],
        }

    relative = str(selected.get("path") or "").strip()
    contract_path = protocol_dir / relative
    if not contract_path.exists():
        return {
            "ok": False,
            "error": "contract_file_not_found",
            "requested_contract_id": selected_id,
            "contract_path": str(contract_path),
        }

    return {
        "ok": True,
        "package": "@jarvis/protocol",
        "version": str(manifest.get("version") or "unknown"),
        "contract_id": selected_id,
        "contract_path": str(contract_path),
        "contract": _read_json(contract_path),
    }
