"""Java API knowledge registry."""
from __future__ import annotations

from typing import TYPE_CHECKING

from migration.iib.knowledge.adapters.java_api_adapter import java_api_entry_from_yaml
from migration.iib.knowledge.models.java_knowledge import JavaKnowledgeEntry

if TYPE_CHECKING:
    from migration.iib.knowledge.loader import KnowledgeLoader


class JavaApiRegistry:
    """Registry for IBM Java API migration knowledge."""

    def __init__(self, loader: "KnowledgeLoader | None" = None) -> None:
        if loader is None:
            from migration.iib.knowledge.loader import KnowledgeLoader

            loader = KnowledgeLoader()
        self._loader = loader
        self._api_cache: dict[str, JavaKnowledgeEntry] | None = None
        self._package_cache: list[JavaKnowledgeEntry] | None = None
        self._third_party_cache: list[JavaKnowledgeEntry] | None = None

    @property
    def loader(self) -> "KnowledgeLoader":
        return self._loader

    def clear_cache(self) -> None:
        self._api_cache = None
        self._package_cache = None
        self._third_party_cache = None

    def list_apis(self) -> list[JavaKnowledgeEntry]:
        return list(self._api_entries().values())

    def get_api(self, api_name: str) -> JavaKnowledgeEntry | None:
        return self._api_entries().get(api_name)

    def resolve_import(self, import_path: str) -> JavaKnowledgeEntry | None:
        for entry in self._package_entries() + self._third_party_entries() + list(self._api_entries().values()):
            if entry.matches_import(import_path):
                return entry
        for entry in self._api_entries().values():
            if import_path.endswith(f".{entry.api_name}"):
                return entry
        return None

    def detect_in_source(self, source: str) -> list[JavaKnowledgeEntry]:
        found: list[JavaKnowledgeEntry] = []
        seen: set[str] = set()
        for entry in self._api_entries().values():
            if entry.api_name and entry.matches_source(source) and entry.api_name not in seen:
                found.append(entry)
                seen.add(entry.api_name)
        return found

    def get_validation_rule(self, rule_id: str) -> dict[str, str] | None:
        return dict(self._loader.java_apis_raw.get("validation_rules", {})).get(rule_id)

    def _api_entries(self) -> dict[str, JavaKnowledgeEntry]:
        if self._api_cache is None:
            self._api_cache = {}
            for record in self._loader.java_apis_raw.get("apis", []):
                entry = java_api_entry_from_yaml(record)
                if entry.api_name:
                    self._api_cache[entry.api_name] = entry
        return self._api_cache

    def _package_entries(self) -> list[JavaKnowledgeEntry]:
        if self._package_cache is None:
            self._package_cache = [
                java_api_entry_from_yaml(record) for record in self._loader.java_apis_raw.get("packages", [])
            ]
        return self._package_cache

    def _third_party_entries(self) -> list[JavaKnowledgeEntry]:
        if self._third_party_cache is None:
            self._third_party_cache = [
                java_api_entry_from_yaml(record) for record in self._loader.java_apis_raw.get("third_party", [])
            ]
        return self._third_party_cache
