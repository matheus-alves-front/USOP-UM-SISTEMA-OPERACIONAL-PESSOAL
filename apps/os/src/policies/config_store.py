from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None


_POLICY_FILES = {
    "risk_policy": "risk_policy.yaml",
    "shell_allowlist": "shell_allowlist.yaml",
    "filesystem_roots": "filesystem_roots.yaml",
    "danger_patterns": "danger_patterns.yaml",
}


def _ensure_yaml_available() -> None:
    if yaml is None:
        raise RuntimeError("PyYAML indisponível no ambiente.")


def _safe_load(path: Path) -> Dict[str, Any]:
    _ensure_yaml_available()
    if not path.exists():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _validate_policy(name: str, payload: Dict[str, Any]) -> None:
    if not isinstance(payload, dict):
        raise ValueError("payload deve ser JSON object")

    if name == "risk_policy":
        rules = payload.get("rules")
        if not isinstance(rules, list):
            raise ValueError("risk_policy.rules deve ser array")
        for item in rules:
            if not isinstance(item, dict):
                raise ValueError("risk_policy.rules deve conter objetos")
        return

    if name == "shell_allowlist":
        allowed = payload.get("allowlist")
        if allowed is None:
            allowed = payload.get("allowed_commands")
        if not isinstance(allowed, list):
            raise ValueError("shell_allowlist.allowlist deve ser array")
        if not all(isinstance(item, str) for item in allowed):
            raise ValueError("shell_allowlist.allowlist deve conter strings")
        return

    if name == "filesystem_roots":
        roots = payload.get("allowed_roots")
        if roots is None:
            roots = payload.get("roots")
        if not isinstance(roots, list):
            raise ValueError("filesystem_roots.allowed_roots deve ser array")
        if not all(isinstance(item, str) for item in roots):
            raise ValueError("filesystem_roots.allowed_roots deve conter strings")
        return

    if name == "danger_patterns":
        deny = payload.get("deny_patterns")
        if not isinstance(deny, list):
            raise ValueError("danger_patterns.deny_patterns deve ser array")
        if not all(isinstance(item, str) for item in deny):
            raise ValueError("danger_patterns.deny_patterns deve conter strings")
        return

    raise ValueError(f"policy_name inválido: {name}")


def read_policy_bundle(policy_dir: Path) -> Dict[str, Any]:
    _ensure_yaml_available()
    out: Dict[str, Any] = {}
    for name, filename in _POLICY_FILES.items():
        out[name] = _safe_load(policy_dir / filename)
    return {"ok": True, "policy_dir": str(policy_dir.resolve()), "policies": out}


def update_policy_config(policy_dir: Path, policy_name: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    _ensure_yaml_available()
    name = (policy_name or "").strip()
    filename = _POLICY_FILES.get(name)
    if not filename:
        raise ValueError(f"policy_name inválido: {policy_name}")

    _validate_policy(name, payload)
    normalized = dict(payload)
    if name == "shell_allowlist":
        allowlist = normalized.get("allowlist")
        if allowlist is None:
            allowlist = normalized.get("allowed_commands", [])
        normalized = {"version": int(normalized.get("version") or 1), "allowlist": allowlist}
    elif name == "filesystem_roots":
        roots = normalized.get("allowed_roots")
        if roots is None:
            roots = normalized.get("roots", [])
        normalized = {"version": int(normalized.get("version") or 1), "allowed_roots": roots}
    elif name == "danger_patterns":
        normalized = {
            "version": int(normalized.get("version") or 1),
            "deny_patterns": normalized.get("deny_patterns", []),
        }
    elif name == "risk_policy":
        normalized = {
            "version": int(normalized.get("version") or 1),
            "rules": normalized.get("rules", []),
        }

    target = (policy_dir / filename).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    serialized = yaml.safe_dump(normalized, allow_unicode=True, sort_keys=False)
    target.write_text(serialized, encoding="utf-8")
    return {
        "ok": True,
        "policy_name": name,
        "path": str(target),
        "policy": normalized,
    }
