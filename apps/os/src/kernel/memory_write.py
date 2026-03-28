from __future__ import annotations

from typing import Any, Dict, List


def memory_write_policy() -> Dict[str, Any]:
    return {
        "auto_write_enabled": False,
        "policy": "Somente tools explícitas podem escrever memória estruturada.",
        "memory_writes": [],
    }
