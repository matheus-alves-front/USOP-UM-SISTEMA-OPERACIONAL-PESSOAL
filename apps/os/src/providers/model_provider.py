from __future__ import annotations

import importlib
import inspect
import os
from typing import Any, Dict, Iterable, Tuple


ProviderMeta = Dict[str, Any]


def _getenv(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _import_symbol(candidates: Iterable[Tuple[str, str]]) -> Any | None:
    for module_name, symbol_name in candidates:
        try:
            module = importlib.import_module(module_name)
            return getattr(module, symbol_name)
        except Exception:
            continue
    return None


def _build_with_signature(cls: Any, values: Dict[str, Any]) -> Any:
    sig = inspect.signature(cls.__init__)
    kwargs: Dict[str, Any] = {}
    for key, value in values.items():
        if value in (None, ""):
            continue
        if key in sig.parameters:
            kwargs[key] = value
    return cls(**kwargs)


def _normalize_provider_name(name: str) -> str:
    normalized = (name or "").strip().lower()
    if normalized in {"anthropic", "claude"}:
        return "claude"
    if normalized in {"google", "gemini"}:
        return "gemini"
    if normalized in {"openai", "ollama"}:
        return normalized
    return "ollama"


def _mask(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 6:
        return "***"
    return f"{value[:3]}***{value[-2:]}"


def _set_sdk_api_key(provider: str, api_key: str) -> None:
    if not api_key:
        return
    if provider == "claude" and not os.getenv("ANTHROPIC_API_KEY"):
        os.environ["ANTHROPIC_API_KEY"] = api_key
    if provider == "gemini" and not os.getenv("GOOGLE_API_KEY"):
        os.environ["GOOGLE_API_KEY"] = api_key
    if provider == "openai" and not os.getenv("OPENAI_API_KEY"):
        os.environ["OPENAI_API_KEY"] = api_key


def _build_ollama_model() -> tuple[Any, ProviderMeta]:
    model_id = _getenv("OLLAMA_MODEL", "qwen2.5:7b")
    host = _getenv("OLLAMA_HOST", "http://localhost:11434")
    api_key = _getenv("OLLAMA_API_KEY")

    cls = _import_symbol([("agno.models.ollama", "Ollama")])
    if cls is not None:
        model = _build_with_signature(
            cls,
            {
                "id": model_id,
                "model": model_id,
                "name": model_id,
                "host": host,
                "base_url": host,
                "url": host,
                "api_key": api_key,
            },
        )
    else:
        # String fallback supported by Agno in most recent releases.
        model = f"ollama:{model_id}"

    metadata: ProviderMeta = {
        "provider": "ollama",
        "model": model_id,
        "host": host,
        "embedding_model": _getenv("OLLAMA_EMBEDDING_MODEL", "nomic-embed-text"),
        "api_key_configured": bool(api_key),
        "api_key_masked": _mask(api_key),
    }
    return model, metadata


def _build_openai_model() -> tuple[Any, ProviderMeta]:
    model_id = _getenv("OPENAI_MODEL", "gpt-5-mini")
    api_key = _getenv("OPENAI_API_KEY")
    base_url = _getenv("OPENAI_BASE_URL")

    _set_sdk_api_key("openai", api_key)

    cls = _import_symbol(
        [
            ("agno.models.openai", "OpenAIResponses"),
            ("agno.models.openai", "OpenAIChat"),
            ("agno.models.openai", "OpenAI"),
        ]
    )
    if cls is not None:
        model = _build_with_signature(
            cls,
            {
                "id": model_id,
                "model": model_id,
                "name": model_id,
                "api_key": api_key,
                "base_url": base_url,
            },
        )
    else:
        model = f"openai:{model_id}"

    metadata: ProviderMeta = {
        "provider": "openai",
        "model": model_id,
        "base_url": base_url or "default",
        "api_key_configured": bool(api_key),
        "api_key_masked": _mask(api_key),
    }
    return model, metadata


def _build_claude_model() -> tuple[Any, ProviderMeta]:
    model_id = _getenv("CLAUDE_MODEL", "claude-sonnet-4-5")
    api_key = _getenv("CLAUDE_API_KEY")

    _set_sdk_api_key("claude", api_key)

    cls = _import_symbol([("agno.models.anthropic", "Claude")])
    if cls is not None:
        model = _build_with_signature(
            cls,
            {
                "id": model_id,
                "model": model_id,
                "name": model_id,
                "api_key": api_key,
            },
        )
    else:
        model = f"anthropic:{model_id}"

    metadata: ProviderMeta = {
        "provider": "claude",
        "model": model_id,
        "api_key_configured": bool(api_key),
        "api_key_masked": _mask(api_key),
    }
    return model, metadata


def _build_gemini_model() -> tuple[Any, ProviderMeta]:
    model_id = _getenv("GEMINI_MODEL", "gemini-2.5-flash")
    api_key = _getenv("GEMINI_API_KEY")

    _set_sdk_api_key("gemini", api_key)

    cls = _import_symbol([("agno.models.google", "Gemini")])
    if cls is not None:
        model = _build_with_signature(
            cls,
            {
                "id": model_id,
                "model": model_id,
                "name": model_id,
                "api_key": api_key,
            },
        )
    else:
        model = f"google:{model_id}"

    metadata: ProviderMeta = {
        "provider": "gemini",
        "model": model_id,
        "api_key_configured": bool(api_key),
        "api_key_masked": _mask(api_key),
    }
    return model, metadata


def build_llm_model() -> tuple[Any, ProviderMeta]:
    provider = _normalize_provider_name(_getenv("LLM_PROVIDER", "ollama"))

    if provider == "ollama":
        return _build_ollama_model()
    if provider == "openai":
        return _build_openai_model()
    if provider == "claude":
        return _build_claude_model()
    if provider == "gemini":
        return _build_gemini_model()

    # Defensive fallback.
    return _build_ollama_model()


def get_provider_metadata() -> ProviderMeta:
    _, metadata = build_llm_model()
    return metadata
