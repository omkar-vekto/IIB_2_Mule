from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

from core.llm.llm_config import LLMConfig, load_llm_config

logger = logging.getLogger(__name__)


class LLMClient:
    def __init__(self, config: LLMConfig | None = None) -> None:
        self.config = config or load_llm_config()
        self._semaphore = asyncio.Semaphore(max(1, self.config.max_concurrent_calls))
        if os.getenv("LLM_DEBUG", "false").lower() in {"1", "true", "yes"}:
            logging.getLogger("LiteLLM").setLevel(logging.DEBUG)
        else:
            logging.getLogger("LiteLLM").setLevel(logging.WARNING)

    async def complete(self, system_prompt: str, user_prompt: str, *, fallback: str = "") -> str:
        if not self.config.enabled or not self.config.has_credentials:
            logger.info("LLM disabled or credentials unavailable; using deterministic fallback")
            return fallback
        try:
            from litellm import acompletion

            logger.info("[llm] Calling model %s", self.config.model)
            async with self._semaphore:
                response = await asyncio.wait_for(
                    acompletion(**_completion_params(self.config, system_prompt, user_prompt)),
                    timeout=self.config.timeout_seconds,
                )
            logger.info("[llm] Model call completed")
            return response["choices"][0]["message"]["content"] or fallback
        except Exception as exc:  # pragma: no cover - depends on provider/network
            logger.warning("LLM completion failed: %s", exc)
            return fallback

    async def complete_json(self, system_prompt: str, user_prompt: str, *, fallback: dict[str, Any]) -> dict[str, Any]:
        import json

        text = await self.complete(system_prompt, user_prompt, fallback=json.dumps(fallback))
        try:
            return json.loads(_extract_json_text(text))
        except json.JSONDecodeError:
            logger.warning("LLM returned non-JSON response; using fallback")
            return fallback


def _completion_params(config: LLMConfig, system_prompt: str, user_prompt: str) -> dict[str, Any]:
    params: dict[str, Any] = {
        "model": config.model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": config.max_tokens,
        "num_retries": config.max_retries,
        **config.extra,
    }

    if not _uses_gemini_3_or_newer(config.model):
        params["temperature"] = config.temperature
        if config.top_p is not None:
            params["top_p"] = config.top_p
        if config.top_k is not None:
            params["top_k"] = config.top_k
    return params


def _uses_gemini_3_or_newer(model: str) -> bool:
    normalized = model.lower().removeprefix("gemini/")
    return normalized.startswith("gemini-3") or normalized.startswith("models/gemini-3")


def _extract_json_text(text: str) -> str:
    import re

    stripped = text.strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", stripped, re.IGNORECASE | re.DOTALL)
    if fenced:
        return fenced.group(1).strip()

    start = min((idx for idx in (stripped.find("{"), stripped.find("[")) if idx != -1), default=-1)
    if start == -1:
        return stripped

    end_char = "}" if stripped[start] == "{" else "]"
    end = stripped.rfind(end_char)
    return stripped[start : end + 1] if end >= start else stripped
