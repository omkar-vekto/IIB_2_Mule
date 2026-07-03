from __future__ import annotations

import logging
from pathlib import Path

from core.llm.llm_client import LLMClient
from migration.iib.ir.iib_ir_models import ValidationErrorDetail

logger = logging.getLogger(__name__)


class FixerAgent:
    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self.llm_client = llm_client or LLMClient()

    async def fix(self, generated_files: dict[str, str], errors: list[ValidationErrorDetail], output_path: Path) -> dict[str, str]:
        fixed = dict(generated_files)
        for artifact, artifact_errors in self._group_errors(errors).items():
            error = artifact_errors[0]
            logger.info("[fix] Repairing %s with %s issue(s)", artifact, len(artifact_errors))
            content = fixed.get(error.artifact)
            if content is None:
                logger.info("[fix] Skipping %s because it is not in generated files", error.artifact)
                continue
            fixed[error.artifact] = await self._fix_artifact(artifact_errors, content)
        logger.info("[fix] Writing repaired artifacts")
        self._write(output_path, fixed)
        return fixed

    async def _fix_artifact(self, errors: list[ValidationErrorDetail], content: str) -> str:
        deterministic = self._deterministic_fix(errors, content)
        if deterministic != content:
            return deterministic
        error_summary = "\n".join(f"- {error.message}" for error in errors)
        return await self.llm_client.complete(
            "You repair Mule 4 migration artifacts. Return only corrected file content.",
            f"Artifact: {errors[0].artifact}\nErrors:\n{error_summary}\nContent:\n{content}",
            fallback=content,
        )

    def _deterministic_fix(self, errors: list[ValidationErrorDetail], content: str) -> str:
        error = errors[0]
        if error.artifact.endswith(".raml") and not content.startswith("#%RAML 1.0"):
            logger.info("[fix] Applied deterministic RAML header fix to %s", error.artifact)
            return "#%RAML 1.0\n" + content
        if error.artifact.endswith(".dwl") and "%dw 2.0" not in content:
            logger.info("[fix] Applied deterministic DataWeave header fix to %s", error.artifact)
            return "%dw 2.0\noutput application/json\n---\n" + content
        return content

    def _group_errors(self, errors: list[ValidationErrorDetail]) -> dict[str, list[ValidationErrorDetail]]:
        grouped: dict[str, list[ValidationErrorDetail]] = {}
        seen: set[tuple[str, str]] = set()
        for error in errors:
            key = (error.artifact, error.message)
            if key in seen:
                continue
            seen.add(key)
            grouped.setdefault(error.artifact, []).append(error)
        return grouped

    def _write(self, output_path: Path, generated: dict[str, str]) -> None:
        for relative_path, content in generated.items():
            path = output_path / relative_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
