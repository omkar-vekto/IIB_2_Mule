from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml


class PropertiesParser:
    def parse(self, path: Path) -> dict[str, Any]:
        suffix = path.suffix.lower()
        if suffix in {".yaml", ".yml"}:
            return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if suffix == ".json":
            return json.loads(path.read_text(encoding="utf-8"))
        result: dict[str, str] = {}
        for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith(("#", "!")):
                continue
            separator = "=" if "=" in line else ":"
            if separator in line:
                key, value = line.split(separator, 1)
                result[key.strip()] = value.strip()
        return result
