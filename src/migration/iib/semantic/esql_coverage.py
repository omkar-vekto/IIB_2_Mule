"""ESQL construct coverage registry loaded from knowledge YAML."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

_COVERAGE_PATH = Path(__file__).resolve().parents[4] / "knowledge" / "iib" / "esql_coverage.yaml"


@lru_cache(maxsize=1)
def load_esql_coverage() -> dict[str, dict[str, str]]:
    if not _COVERAGE_PATH.exists():
        return {"statements": {}, "functions": {}, "message_trees": {}}
    data = yaml.safe_load(_COVERAGE_PATH.read_text(encoding="utf-8")) or {}
    return {
        "statements": dict(data.get("statements") or {}),
        "functions": dict(data.get("functions") or {}),
        "message_trees": dict(data.get("message_trees") or {}),
    }


def coverage_status(category: str, name: str) -> str:
    registry = load_esql_coverage().get(category, {})
    return registry.get(name, registry.get(name.upper(), "unsupported"))


def is_supported(category: str, name: str) -> bool:
    return coverage_status(category, name) == "supported"


def coverage_summary() -> dict[str, Any]:
    coverage = load_esql_coverage()
    summary: dict[str, Any] = {}
    for category, entries in coverage.items():
        counts = {"supported": 0, "partial": 0, "manual_review": 0, "unsupported": 0}
        for status in entries.values():
            key = status if status in counts else "unsupported"
            counts[key] += 1
        summary[category] = counts
    return summary
