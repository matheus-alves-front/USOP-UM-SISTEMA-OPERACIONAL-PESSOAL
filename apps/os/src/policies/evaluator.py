from __future__ import annotations

import fnmatch
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None


def _safe_load_yaml(path: Path) -> Dict[str, Any]:
    if not path.exists() or yaml is None:
        return {}
    try:
        raw = path.read_text(encoding="utf-8")
    except Exception:
        return {}
    try:
        parsed = yaml.safe_load(raw) or {}
    except Exception:
        return {}
    return parsed if isinstance(parsed, dict) else {}


@dataclass
class ShellPolicyDecision:
    allowed: bool
    requires_confirmation: bool
    risk_level: str
    required_gate: str
    reason: str
    command_name: str
    blocked_hard: bool = False


class PolicyEvaluator:
    def __init__(self, policy_dir: Path):
        self.policy_dir = policy_dir
        self.risk_policy = _safe_load_yaml(policy_dir / "risk_policy.yaml")
        self.shell_allowlist = _safe_load_yaml(policy_dir / "shell_allowlist.yaml")
        self.filesystem_roots = _safe_load_yaml(policy_dir / "filesystem_roots.yaml")
        self.danger_patterns = _safe_load_yaml(policy_dir / "danger_patterns.yaml")

    def allowed_shell_commands(self) -> List[str]:
        rows = self.shell_allowlist.get("allowlist", [])
        if not isinstance(rows, list):
            return []
        return [str(item).strip() for item in rows if str(item).strip()]

    def allowed_filesystem_roots(self) -> List[str]:
        rows = self.filesystem_roots.get("allowed_roots", [])
        if not isinstance(rows, list):
            return []
        return [str(item).strip() for item in rows if str(item).strip()]

    def danger_deny_patterns(self) -> List[str]:
        rows = self.danger_patterns.get("deny_patterns", [])
        if not isinstance(rows, list):
            return []
        return [str(item).strip() for item in rows if str(item).strip()]

    def _risk_from_policy(self, command: str) -> tuple[str, str]:
        rules = self.risk_policy.get("rules", [])
        if not isinstance(rules, list):
            rules = []
        text = (command or "").strip().lower()
        for row in rules:
            if not isinstance(row, dict):
                continue
            pattern = str(row.get("match", "*")).strip() or "*"
            if fnmatch.fnmatch(text, pattern.lower()):
                risk = str(row.get("risk_level", "low")).strip().lower() or "low"
                gate = str(row.get("required_gate", "none")).strip().lower() or "none"
                return risk, gate
        return "low", "none"

    def evaluate_shell_command(self, command: str) -> ShellPolicyDecision:
        text = (command or "").strip()
        if not text:
            return ShellPolicyDecision(
                allowed=False,
                requires_confirmation=False,
                risk_level="low",
                required_gate="none",
                reason="command é obrigatório.",
                command_name="",
                blocked_hard=True,
            )
        try:
            cmd_name = shlex.split(text)[0]
        except Exception:
            cmd_name = text.split()[0] if text.split() else text

        for pattern in self.danger_deny_patterns():
            if pattern.lower() in text.lower():
                return ShellPolicyDecision(
                    allowed=False,
                    requires_confirmation=True,
                    risk_level="high",
                    required_gate="confirm",
                    reason=f"Comando bloqueado por danger pattern: {pattern}",
                    command_name=cmd_name,
                    blocked_hard=True,
                )

        allowed = cmd_name in set(self.allowed_shell_commands())
        risk_level, gate = self._risk_from_policy(text)
        if not allowed:
            return ShellPolicyDecision(
                allowed=False,
                requires_confirmation=True,
                risk_level="medium",
                required_gate="confirm",
                reason=f"Comando fora de allowlist: {cmd_name}",
                command_name=cmd_name,
                blocked_hard=False,
            )

        requires_confirmation = gate in {"confirm", "master"}
        return ShellPolicyDecision(
            allowed=True,
            requires_confirmation=requires_confirmation,
            risk_level=risk_level,
            required_gate=gate,
            reason="ok",
            command_name=cmd_name,
            blocked_hard=False,
        )

