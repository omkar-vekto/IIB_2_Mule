from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class LLMConfig(BaseModel):
    provider: str = "gemini"
    model: str = "gemini/gemini-3-flash-preview"
    temperature: float = 0.1
    top_p: float | None = None
    top_k: int | None = None
    max_tokens: int = 16384
    timeout_seconds: int = 1200
    max_retries: int = 2
    retry_wait_seconds: int = 60
    max_concurrent_calls: int = 2
    api_key_env: str | None = "GEMINI_API_KEY"
    enabled: bool = True
    extra: dict[str, Any] = Field(default_factory=dict)

    @property
    def has_credentials(self) -> bool:
        if self.provider == "vertex_ai":
            return bool(os.getenv("GOOGLE_APPLICATION_CREDENTIALS") or os.getenv("VERTEX_AI_PROJECT"))
        return not self.api_key_env or bool(os.getenv(self.api_key_env))


def load_llm_config(config_path: Path | None = None) -> LLMConfig:
    default_path = Path(__file__).resolve().parents[3] / "config" / "llm_config.yaml"
    _load_env(default_path.parents[1] / ".env")
    path = config_path or default_path
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    data = _expand_env(data or {})
    env_config = _config_from_env()
    merged = {**data, **env_config}
    known = {field: merged.pop(field) for field in list(merged.keys()) if field in LLMConfig.model_fields}
    return LLMConfig(**known, extra=merged)


def _load_env(env_path: Path) -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv(env_path)
    except Exception:
        if not env_path.exists():
            return
        for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _config_from_env() -> dict[str, Any]:
    vertex_enabled = _env_bool("VERTEX_AI", default=False)
    explicit_model = os.getenv("LITELLM_MODEL") or os.getenv("LLM_MODEL")
    provider = (os.getenv("LLM_PROVIDER") or "").lower().strip()

    if vertex_enabled:
        model = _with_prefix(os.getenv("VERTEX_AI_MODEL") or os.getenv("GEMINI_MODEL") or explicit_model, "vertex_ai")
        return {
            "provider": "vertex_ai",
            "model": model,
            "api_key_env": None,
            "temperature": _env_float("LLM_TEMPERATURE", 0.1),
            "top_p": _env_float("LLM_TOP_P", None),
            "top_k": _env_int_or_none("LLM_TOP_K"),
            "max_tokens": _env_int("LLM_MAX_OUTPUT_TOKENS", 16384),
            "timeout_seconds": _env_int("LLM_TIMEOUT", 1200),
            "max_retries": _env_int("MAX_RETRIES", 2),
            "retry_wait_seconds": _env_int("LLM_RETRY_WAIT_SECONDS", 60),
            "max_concurrent_calls": _env_int("MAX_CONCURRENT_LLM_CALLS", 2),
            "extra": {
                "vertex_project": os.getenv("VERTEX_AI_PROJECT"),
                "vertex_location": os.getenv("VERTEX_AI_LOCATION", "global"),
            },
        }

    if provider in {"openai", "anthropic", "claude", "gemini"} and explicit_model:
        return _provider_config(provider, explicit_model)
    if os.getenv("GEMINI_MODEL"):
        return _provider_config("gemini", os.getenv("GEMINI_MODEL", "gemini-3-flash-preview"))
    if os.getenv("OPENAI_MODEL"):
        return _provider_config("openai", os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
    if os.getenv("ANTHROPIC_MODEL") or os.getenv("CLAUDE_MODEL"):
        return _provider_config("anthropic", os.getenv("ANTHROPIC_MODEL") or os.getenv("CLAUDE_MODEL", "claude-3-5-sonnet-latest"))
    if explicit_model:
        return {
            "provider": provider or "litellm",
            "model": explicit_model,
            "api_key_env": _infer_api_key_env(explicit_model),
            "temperature": _env_float("LLM_TEMPERATURE", 0.1),
            "top_p": _env_float("LLM_TOP_P", None),
            "top_k": _env_int_or_none("LLM_TOP_K"),
            "max_tokens": _env_int("LLM_MAX_OUTPUT_TOKENS", 16384),
            "timeout_seconds": _env_int("LLM_TIMEOUT", 1200),
            "max_retries": _env_int("MAX_RETRIES", 2),
            "retry_wait_seconds": _env_int("LLM_RETRY_WAIT_SECONDS", 60),
            "max_concurrent_calls": _env_int("MAX_CONCURRENT_LLM_CALLS", 2),
        }
    return _provider_config("gemini", "gemini-3-flash-preview")


def _provider_config(provider: str, model: str) -> dict[str, Any]:
    normalized_provider = "anthropic" if provider == "claude" else provider
    prefix = {"gemini": "gemini", "anthropic": "anthropic"}.get(normalized_provider)
    return {
        "provider": normalized_provider,
        "model": _with_prefix(model, prefix) if prefix else model,
        "api_key_env": {
            "gemini": "GEMINI_API_KEY",
            "openai": "OPENAI_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
        }.get(normalized_provider),
        "temperature": _env_float("LLM_TEMPERATURE", 0.1),
        "top_p": _env_float("LLM_TOP_P", None),
        "top_k": _env_int_or_none("LLM_TOP_K"),
        "max_tokens": _env_int("LLM_MAX_OUTPUT_TOKENS", 16384),
        "timeout_seconds": _env_int("LLM_TIMEOUT", 1200),
        "max_retries": _env_int("MAX_RETRIES", 2),
        "retry_wait_seconds": _env_int("LLM_RETRY_WAIT_SECONDS", 60),
        "max_concurrent_calls": _env_int("MAX_CONCURRENT_LLM_CALLS", 2),
    }


def _with_prefix(model: str | None, prefix: str | None) -> str:
    value = model or "gemini-3-flash-preview"
    if not prefix or "/" in value:
        return value
    return f"{prefix}/{value}"


def _infer_api_key_env(model: str) -> str | None:
    lowered = model.lower()
    if lowered.startswith("gemini/"):
        return "GEMINI_API_KEY"
    if lowered.startswith("anthropic/") or "claude" in lowered:
        return "ANTHROPIC_API_KEY"
    if lowered.startswith("openai/") or lowered.startswith("gpt-"):
        return "OPENAI_API_KEY"
    return None


def _expand_env(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _expand_env(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_expand_env(item) for item in value]
    if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        return os.getenv(value[2:-1])
    return value


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_int_or_none(name: str) -> int | None:
    raw = os.getenv(name)
    if raw in (None, ""):
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _env_float(name: str, default: float | None) -> float | None:
    raw = os.getenv(name)
    if raw in (None, ""):
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y"}
