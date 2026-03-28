from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List


def list_download_artifacts(runtime_dir: Path, *, limit: int = 100) -> Dict[str, Any]:
    outgoing = (runtime_dir / "device_bridge" / "outgoing").resolve()
    outgoing.mkdir(parents=True, exist_ok=True)
    files: List[Dict[str, Any]] = []
    for item in sorted(outgoing.glob("*"), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True):
        if not item.is_file():
            continue
        stat = item.stat()
        files.append(
            {
                "artifact_name": item.name,
                "path": str(item),
                "size_bytes": stat.st_size,
                "updated_at": stat.st_mtime,
                "download_path": f"/device-fabric/artifacts/{item.name}",
            }
        )
        if len(files) >= max(1, min(limit, 1000)):
            break
    return {
        "ok": True,
        "count": len(files),
        "runtime_outgoing_dir": str(outgoing),
        "items": files,
    }

