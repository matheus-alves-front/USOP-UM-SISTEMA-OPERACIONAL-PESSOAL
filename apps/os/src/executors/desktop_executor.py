from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import webbrowser
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, quote_plus, unquote, urljoin, urlparse
from uuid import uuid4

from src.policies.evaluator import PolicyEvaluator, ShellPolicyDecision

try:
    from playwright.sync_api import sync_playwright
except Exception:  # pragma: no cover
    sync_playwright = None


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _slug(value: str, fallback: str = "item") -> str:
    raw = (value or "").strip().lower()
    cleaned = "".join(ch if ch.isalnum() else "." for ch in raw).strip(".")
    while ".." in cleaned:
        cleaned = cleaned.replace("..", ".")
    return cleaned or fallback


@dataclass
class DesktopExecutionMode:
    mode: str
    source: str


class DesktopExecutor:
    def __init__(self, runtime_dir: Path, policy_dir: Path):
        self.runtime_dir = runtime_dir
        self.policy = PolicyEvaluator(policy_dir=policy_dir)
        self.evidence_dir = runtime_dir / "evidence" / "desktop"
        self.evidence_dir.mkdir(parents=True, exist_ok=True)

    def allowed_roots(self, extra_csv: str = "") -> List[Path]:
        roots = [item for item in self.policy.allowed_filesystem_roots() if item]
        if extra_csv.strip():
            roots.extend(item.strip() for item in extra_csv.split(",") if item.strip())
        if not roots:
            roots = [str(Path(__file__).resolve().parents[4]), "/tmp"]
        out: List[Path] = []
        for item in roots:
            try:
                out.append(Path(item).expanduser().resolve())
            except Exception:
                continue
        return out

    def resolve_allowed_path(self, file_path: str, extra_roots_csv: str = "") -> Path:
        candidate = Path(file_path).expanduser().resolve()
        for root in self.allowed_roots(extra_csv=extra_roots_csv):
            try:
                candidate.relative_to(root)
                return candidate
            except Exception:
                continue
        raise ValueError(f"path fora de roots permitidas: {candidate}")

    def resolve_execution_mode(self, requested_mode: str, configured_mode: str = "") -> DesktopExecutionMode:
        requested = (requested_mode or "").strip().lower()
        configured = (configured_mode or "").strip().lower()
        if requested in {"interactive", "background"}:
            return DesktopExecutionMode(mode=requested, source="request")
        # "auto" inherits explicit configured mode when available.
        if requested == "auto":
            if configured in {"interactive", "background"}:
                return DesktopExecutionMode(mode=configured, source="configured")
            return DesktopExecutionMode(mode="auto", source="request")
        if configured in {"interactive", "background", "auto"}:
            return DesktopExecutionMode(mode=configured, source="configured")
        env_mode = (os.getenv("DESKTOP_EXECUTION_MODE", "auto") or "auto").strip().lower()
        if env_mode not in {"interactive", "background", "auto"}:
            env_mode = "auto"
        return DesktopExecutionMode(mode=env_mode, source="env")

    def shell_run(
        self,
        *,
        command: str,
        timeout_seconds: int,
        approved: bool,
        cwd: str,
        requested_mode: str,
        configured_mode: str,
        allowed_roots_csv: str = "",
    ) -> Dict[str, Any]:
        mode = self.resolve_execution_mode(requested_mode, configured_mode)
        decision: ShellPolicyDecision = self.policy.evaluate_shell_command(command)
        if decision.blocked_hard:
            return {
                "ok": False,
                "status": "blocked",
                "requires_confirmation": True,
                "risk_level": decision.risk_level,
                "required_gate": decision.required_gate,
                "reason": decision.reason,
                "execution_mode": mode.mode,
            }
        if decision.requires_confirmation and not approved:
            return {
                "ok": False,
                "status": "awaiting_confirmation",
                "requires_confirmation": True,
                "risk_level": decision.risk_level,
                "required_gate": decision.required_gate,
                "reason": decision.reason,
                "execution_mode": mode.mode,
                "command_preview": command,
            }

        workdir = None
        if (cwd or "").strip():
            workdir = str(self.resolve_allowed_path(cwd, extra_roots_csv=allowed_roots_csv))
        elif mode.mode == "interactive":
            # Interactive defaults to project root when possible.
            workdir = str(Path(__file__).resolve().parents[4])

        started = _utc_iso()
        effective_timeout = max(1, min(int(timeout_seconds), 600))
        try:
            proc = subprocess.run(
                command,
                shell=True,
                cwd=workdir,
                capture_output=True,
                text=True,
                timeout=effective_timeout,
            )
            finished = _utc_iso()
            evidence = {
                "kind": "shell_execution",
                "command": command,
                "returncode": proc.returncode,
                "stdout": proc.stdout[-8000:],
                "stderr": proc.stderr[-8000:],
                "started_at": started,
                "finished_at": finished,
                "execution_mode": mode.mode,
            }
            evidence_name = f"shell-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:8]}.json"
            evidence_path = self.evidence_dir / evidence_name
            evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
            return {
                "ok": proc.returncode == 0,
                "status": "completed" if proc.returncode == 0 else "failed",
                "returncode": proc.returncode,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
                "execution_mode": mode.mode,
                "mode_source": mode.source,
                "risk_level": decision.risk_level,
                "required_gate": decision.required_gate,
                "started_at": started,
                "finished_at": finished,
                "evidence_ref": str(evidence_path.resolve()),
            }
        except subprocess.TimeoutExpired as exc:
            finished = _utc_iso()
            evidence = {
                "kind": "shell_execution_timeout",
                "command": command,
                "timeout_seconds": effective_timeout,
                "started_at": started,
                "finished_at": finished,
                "stdout": (exc.stdout or "")[-8000:] if isinstance(exc.stdout, str) else "",
                "stderr": (exc.stderr or "")[-8000:] if isinstance(exc.stderr, str) else "",
            }
            evidence_name = f"shell-timeout-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:8]}.json"
            evidence_path = self.evidence_dir / evidence_name
            evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
            return {
                "ok": False,
                "status": "timeout",
                "returncode": None,
                "stdout": exc.stdout,
                "stderr": exc.stderr,
                "execution_mode": mode.mode,
                "mode_source": mode.source,
                "risk_level": decision.risk_level,
                "required_gate": decision.required_gate,
                "started_at": started,
                "finished_at": finished,
                "evidence_ref": str(evidence_path.resolve()),
            }

    def fs_diff_preview(self, *, file_path: str, new_content: str, allowed_roots_csv: str = "") -> Dict[str, Any]:
        from difflib import unified_diff

        target = self.resolve_allowed_path(file_path, extra_roots_csv=allowed_roots_csv)
        old_content = target.read_text(encoding="utf-8") if target.exists() else ""
        old_lines = old_content.splitlines(keepends=True)
        new_lines = new_content.splitlines(keepends=True)
        diff = "".join(
            unified_diff(
                old_lines,
                new_lines,
                fromfile=f"a/{target.name}",
                tofile=f"b/{target.name}",
            )
        )
        if not diff:
            diff = "(sem alterações)"
        return {
            "ok": True,
            "path": str(target),
            "old_hash": _sha256_text(old_content),
            "new_hash": _sha256_text(new_content),
            "diff": diff,
            "requires_confirmation": False,
        }

    def fs_apply_patch(
        self,
        *,
        file_path: str,
        new_content: str,
        expected_old_hash: str = "",
        allowed_roots_csv: str = "",
    ) -> Dict[str, Any]:
        preview = self.fs_diff_preview(file_path=file_path, new_content=new_content, allowed_roots_csv=allowed_roots_csv)
        target = Path(str(preview["path"]))
        old_content = target.read_text(encoding="utf-8") if target.exists() else ""
        old_hash = _sha256_text(old_content)
        expected = (expected_old_hash or "").strip()
        if expected and expected != old_hash:
            return {
                "ok": False,
                "status": "conflict",
                "message": "expected_old_hash não confere; patch não aplicado.",
                "path": str(target),
                "old_hash": old_hash,
                "expected_old_hash": expected,
                "diff": preview["diff"],
            }

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(new_content, encoding="utf-8")
        evidence = {
            "kind": "fs_patch",
            "path": str(target),
            "old_hash": old_hash,
            "new_hash": _sha256_text(new_content),
            "diff": preview["diff"],
            "applied_at": _utc_iso(),
        }
        evidence_name = f"fs-patch-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:8]}.json"
        evidence_path = self.evidence_dir / evidence_name
        evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        return {
            "ok": True,
            "status": "applied",
            "path": str(target),
            "old_hash": old_hash,
            "new_hash": _sha256_text(new_content),
            "diff": preview["diff"],
            "evidence_ref": str(evidence_path.resolve()),
        }

    def fs_move(
        self,
        *,
        source_path: str,
        destination_path: str,
        approved: bool,
        allowed_roots_csv: str = "",
    ) -> Dict[str, Any]:
        source = self.resolve_allowed_path(source_path, extra_roots_csv=allowed_roots_csv)
        destination = self.resolve_allowed_path(destination_path, extra_roots_csv=allowed_roots_csv)
        if not approved:
            return {
                "ok": False,
                "status": "awaiting_confirmation",
                "requires_confirmation": True,
                "required_gate": "confirm",
                "risk_level": "high",
                "preview": {"source": str(source), "destination": str(destination)},
            }
        if not source.exists():
            return {"ok": False, "status": "missing", "message": f"source não existe: {source}"}
        destination.parent.mkdir(parents=True, exist_ok=True)
        source.rename(destination)
        evidence = {
            "kind": "fs_move",
            "source": str(source),
            "destination": str(destination),
            "applied_at": _utc_iso(),
        }
        evidence_name = f"fs-move-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:8]}.json"
        evidence_path = self.evidence_dir / evidence_name
        evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": True, "status": "completed", "evidence_ref": str(evidence_path.resolve())}

    def fs_delete(self, *, file_path: str, approved: bool, allowed_roots_csv: str = "") -> Dict[str, Any]:
        target = self.resolve_allowed_path(file_path, extra_roots_csv=allowed_roots_csv)
        if not approved:
            return {
                "ok": False,
                "status": "awaiting_confirmation",
                "requires_confirmation": True,
                "required_gate": "confirm",
                "risk_level": "high",
                "preview": {"target": str(target)},
            }
        if not target.exists():
            return {"ok": False, "status": "missing", "message": f"path não existe: {target}"}
        if target.is_dir():
            return {"ok": False, "status": "blocked", "message": "delete de diretório não permitido por esta tool."}
        target.unlink()
        evidence = {
            "kind": "fs_delete",
            "target": str(target),
            "applied_at": _utc_iso(),
        }
        evidence_name = f"fs-delete-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:8]}.json"
        evidence_path = self.evidence_dir / evidence_name
        evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": True, "status": "completed", "evidence_ref": str(evidence_path.resolve())}

    def browser_open_url(self, *, url: str, requested_mode: str, configured_mode: str) -> Dict[str, Any]:
        mode = self.resolve_execution_mode(requested_mode, configured_mode)
        target = (url or "").strip()
        if not target.startswith(("http://", "https://")):
            return {"ok": False, "status": "invalid", "message": "URL deve iniciar com http:// ou https://"}

        ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        before_ref = self.evidence_dir / f"browser-before-{ts}-{uuid4().hex[:8]}.png"
        after_ref = self.evidence_dir / f"browser-after-{ts}-{uuid4().hex[:8]}.png"
        event_log = []

        if sync_playwright is not None:
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=(mode.mode != "interactive"))
                    page = browser.new_page()
                    page.goto("about:blank")
                    page.screenshot(path=str(before_ref))
                    page.goto(target, wait_until="domcontentloaded")
                    page.screenshot(path=str(after_ref))
                    browser.close()
                    event_log.extend(["browser.opened", "browser.screenshot.before", "browser.screenshot.after"])
                    return {
                        "ok": True,
                        "status": "completed",
                        "url": target,
                        "execution_mode": mode.mode,
                        "mode_source": mode.source,
                        "screenshot_before_ref": str(before_ref.resolve()),
                        "screenshot_after_ref": str(after_ref.resolve()),
                        "event_log": event_log,
                    }
            except Exception as exc:
                event_log.append(f"playwright_error:{exc}")

        # Interactive mode must be visibly driven by Playwright headful.
        if mode.mode == "interactive":
            return {
                "ok": False,
                "status": "unavailable",
                "url": target,
                "execution_mode": mode.mode,
                "mode_source": mode.source,
                "message": "Modo interactive requer Playwright/headful para garantir execução visível. Fallback não é permitido.",
                "event_log": event_log,
            }

        # Fallback when Playwright is unavailable in non-interactive modes.
        opened_system = False
        if mode.mode == "auto":
            try:
                opened_system = bool(webbrowser.open(target, new=2))
                if opened_system:
                    event_log.append("browser.opened.via_system")
                else:
                    event_log.append("browser.open_failed:false_return")
            except Exception as exc:
                event_log.append(f"browser.open_failed:{exc}")

        before_ref.write_text("placeholder_before", encoding="utf-8")
        after_ref.write_text("placeholder_after", encoding="utf-8")
        return {
            "ok": True,
            "status": "completed_with_fallback",
            "url": target,
            "execution_mode": mode.mode,
            "mode_source": mode.source,
            "screenshot_before_ref": str(before_ref.resolve()),
            "screenshot_after_ref": str(after_ref.resolve()),
            "event_log": event_log,
        }

    def browser_search_extract(
        self,
        *,
        query: str,
        max_results: int = 5,
        requested_mode: str = "",
        configured_mode: str = "",
    ) -> Dict[str, Any]:
        import requests
        from bs4 import BeautifulSoup

        mode = self.resolve_execution_mode(requested_mode, configured_mode)
        text = (query or "").strip()
        if not text:
            return {"ok": False, "status": "invalid", "message": "query é obrigatório"}
        limit = max(1, min(int(max_results), 10))
        headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
        items: List[Dict[str, str]] = []
        backend = "duckduckgo_html"
        ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        before_ref = self.evidence_dir / f"browser-search-before-{ts}-{uuid4().hex[:8]}.png"
        after_ref = self.evidence_dir / f"browser-search-after-{ts}-{uuid4().hex[:8]}.png"

        def _normalize_search_href(href: str, base_url: str) -> str:
            value = (href or "").strip()
            if not value:
                return ""
            if value.startswith("//"):
                value = "https:" + value
            if value.startswith("/"):
                value = urljoin(base_url, value)
            if value.startswith(("javascript:", "mailto:", "#")):
                return ""
            parsed = urlparse(value)
            host = (parsed.netloc or "").lower()
            if "duckduckgo.com" in host and parsed.path.startswith("/l/"):
                params = parse_qs(parsed.query)
                uddg = (params.get("uddg") or [""])[0]
                if uddg:
                    return unquote(uddg)
            return value

        seen_urls: set[str] = set()

        def _append_item(title: str, url: str, snippet: str) -> None:
            if len(items) >= limit:
                return
            t = (title or "").strip()
            u = (url or "").strip()
            s = (snippet or "").strip()
            if not t or not u:
                return
            if u in seen_urls:
                return
            seen_urls.add(u)
            items.append({"title": t, "url": u, "snippet": s})

        def _parse_generic_links(html: str, base_url: str) -> None:
            soup = BeautifulSoup(html, "html.parser")
            for anchor in soup.select("a[href]"):
                href = _normalize_search_href(str(anchor.get("href", "")), base_url=base_url)
                if not href:
                    continue
                title = anchor.get_text(" ", strip=True)
                if not title:
                    continue
                _append_item(title=title, url=href, snippet="")
                if len(items) >= limit:
                    break

        def _parse_duckduckgo_html(html: str) -> None:
            soup = BeautifulSoup(html, "html.parser")
            for node in soup.select(".result"):
                title_el = node.select_one("a.result__a") or node.select_one("a[href]")
                if title_el is None:
                    continue
                snippet_el = node.select_one(".result__snippet") or node.select_one(".result__extras__url")
                _append_item(
                    title=title_el.get_text(" ", strip=True),
                    url=_normalize_search_href(str(title_el.get("href", "")).strip(), base_url="https://duckduckgo.com"),
                    snippet=snippet_el.get_text(" ", strip=True) if snippet_el else "",
                )
            if not items:
                _parse_generic_links(html, base_url="https://duckduckgo.com")

        def _parse_duckduckgo_lite(html: str) -> None:
            soup = BeautifulSoup(html, "html.parser")
            for anchor in soup.select("a.result-link, td a[href]"):
                href = _normalize_search_href(str(anchor.get("href", "")).strip(), base_url="https://lite.duckduckgo.com")
                title = anchor.get_text(" ", strip=True)
                if not href or not title:
                    continue
                _append_item(title=title, url=href, snippet="")
                if len(items) >= limit:
                    break
            if not items:
                _parse_generic_links(html, base_url="https://lite.duckduckgo.com")

        def _parse_bing_html(html: str) -> None:
            soup = BeautifulSoup(html, "html.parser")
            for node in soup.select("li.b_algo"):
                title_el = node.select_one("h2 a")
                if title_el is None:
                    continue
                snippet_el = node.select_one(".b_caption p")
                _append_item(
                    title=title_el.get_text(" ", strip=True),
                    url=_normalize_search_href(str(title_el.get("href", "")).strip(), base_url="https://www.bing.com"),
                    snippet=snippet_el.get_text(" ", strip=True) if snippet_el else "",
                )
            if not items:
                _parse_generic_links(html, base_url="https://www.bing.com")

        errors: List[str] = []

        def _persist_and_return() -> Dict[str, Any]:
            evidence_name = f"browser-search-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:8]}.json"
            evidence_path = self.evidence_dir / evidence_name
            evidence_path.write_text(
                json.dumps(
                    {
                        "query": text,
                        "items": items,
                        "backend": backend,
                        "errors": errors,
                        "captured_at": _utc_iso(),
                        "execution_mode": mode.mode,
                        "mode_source": mode.source,
                        "screenshot_before_ref": str(before_ref.resolve()) if before_ref.exists() else None,
                        "screenshot_after_ref": str(after_ref.resolve()) if after_ref.exists() else None,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            return {
                "ok": True,
                "status": "completed",
                "query": text,
                "count": len(items),
                "items": items,
                "backend": backend,
                "errors": errors,
                "execution_mode": mode.mode,
                "mode_source": mode.source,
                "screenshot_before_ref": str(before_ref.resolve()) if before_ref.exists() else None,
                "screenshot_after_ref": str(after_ref.resolve()) if after_ref.exists() else None,
                "evidence_ref": str(evidence_path.resolve()),
            }

        if sync_playwright is not None:
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=(mode.mode != "interactive"))
                    page = browser.new_page()
                    page.goto("about:blank", wait_until="domcontentloaded")
                    page.screenshot(path=str(before_ref))

                    backend = "playwright_duckduckgo_html"
                    page.goto(f"https://duckduckgo.com/html/?q={quote_plus(text)}", wait_until="domcontentloaded")
                    html = page.content()
                    _parse_duckduckgo_html(html)

                    if not items:
                        backend = "playwright_duckduckgo_lite"
                        page.goto(f"https://lite.duckduckgo.com/lite/?q={quote_plus(text)}", wait_until="domcontentloaded")
                        html = page.content()
                        _parse_duckduckgo_lite(html)

                    if not items:
                        backend = "playwright_bing_html"
                        page.goto(f"https://www.bing.com/search?q={quote_plus(text)}", wait_until="domcontentloaded")
                        html = page.content()
                        _parse_bing_html(html)

                    page.screenshot(path=str(after_ref))
                    browser.close()
                    items[:] = items[:limit]
                    return _persist_and_return()
            except Exception as exc:
                errors.append(f"playwright:{exc}")

        # Interactive mode must be visibly driven by Playwright headful.
        if mode.mode == "interactive":
            return {
                "ok": False,
                "status": "unavailable",
                "query": text,
                "count": 0,
                "items": [],
                "backend": "playwright_required",
                "errors": errors,
                "execution_mode": mode.mode,
                "mode_source": mode.source,
                "message": "Modo interactive requer Playwright/headful para pesquisa visível. Fallback não é permitido.",
            }

        try:
            resp = requests.get("https://duckduckgo.com/html/", params={"q": text}, timeout=15, headers=headers)
            _parse_duckduckgo_html(resp.text)
        except Exception as exc:
            errors.append(f"duckduckgo_html:{exc}")

        if not items:
            backend = "duckduckgo_lite"
            try:
                resp = requests.get("https://lite.duckduckgo.com/lite/", params={"q": text}, timeout=15, headers=headers)
                _parse_duckduckgo_lite(resp.text)
            except Exception as exc:
                errors.append(f"duckduckgo_lite:{exc}")

        if not items:
            backend = "bing_html"
            try:
                resp = requests.get("https://www.bing.com/search", params={"q": text}, timeout=15, headers=headers)
                _parse_bing_html(resp.text)
            except Exception as exc:
                errors.append(f"bing_html:{exc}")

        items[:] = items[:limit]
        return _persist_and_return()
