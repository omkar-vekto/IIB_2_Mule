"""Message Tree Registry — knowledge-driven lookup for IBM message tree semantics."""
from __future__ import annotations

from typing import TYPE_CHECKING

from migration.iib.knowledge.adapters.message_tree_adapter import message_tree_entry_from_yaml
from migration.iib.knowledge.models.message_tree import MessageTreeKnowledgeEntry, TreeOperationKind

if TYPE_CHECKING:
    from migration.iib.knowledge.loader import KnowledgeLoader

KNOWN_ROOTS = {
    "InputRoot",
    "OutputRoot",
    "Environment",
    "LocalEnvironment",
    "InputLocalEnvironment",
    "ExceptionList",
    "Properties",
    "MQMD",
    "RFH2",
    "HTTPInputHeader",
    "HTTPResponseHeader",
    "Shared",
}


class MessageTreeRegistry:
    """Registry for message tree knowledge entries loaded from YAML."""

    def __init__(self, loader: "KnowledgeLoader | None" = None) -> None:
        if loader is None:
            from migration.iib.knowledge.loader import KnowledgeLoader

            loader = KnowledgeLoader()
        self._loader = loader
        self._cache: dict[str, MessageTreeKnowledgeEntry] | None = None
        self._validation_catalog: dict[str, dict[str, str]] | None = None

    @property
    def loader(self) -> "KnowledgeLoader":
        return self._loader

    def clear_cache(self) -> None:
        self._cache = None
        self._validation_catalog = None

    def list_trees(self) -> list[MessageTreeKnowledgeEntry]:
        return list(self._entries().values())

    def get_tree(self, tree_name: str, domain: str | None = None) -> MessageTreeKnowledgeEntry | None:
        key = f"{tree_name}.{domain}" if domain else tree_name
        return self._entries().get(key)

    def resolve_path(self, esql_path: str) -> MessageTreeKnowledgeEntry | None:
        """Longest-prefix lookup for an ESQL tree path like InputRoot.JSON.Data.field."""
        parsed = self.parse_path(esql_path)
        if not parsed:
            return None
        tree_name, domain, _field = parsed
        if domain:
            entry = self.get_tree(tree_name, domain)
            if entry:
                return entry
        return self.get_tree(tree_name)

    def parse_path(self, esql_path: str) -> tuple[str, str | None, str | None] | None:
        path = esql_path.strip()
        if not path:
            return None
        parts = path.split(".")
        if not parts:
            return None
        root = parts[0]
        if root not in KNOWN_ROOTS:
            for candidate in KNOWN_ROOTS:
                if candidate.lower() == root.lower():
                    root = candidate
                    break
            else:
                return None
        domain: str | None = None
        field_path: str | None = None
        if root in {"InputRoot", "OutputRoot"} and len(parts) > 1:
            domain = parts[1]
            if len(parts) > 2:
                field_path = ".".join(parts[2:])
        elif len(parts) > 1:
            field_path = ".".join(parts[1:])
        return root, domain, field_path

    def classify_operation(self, esql_path: str, access: str) -> TreeOperationKind:
        entry = self.resolve_path(esql_path)
        if entry is None:
            return TreeOperationKind.UNKNOWN
        return entry.classify_access(access)

    def mule_expression(self, esql_path: str) -> str:
        entry = self.resolve_path(esql_path)
        if entry is None:
            return "payload"
        parsed = self.parse_path(esql_path)
        template = entry.mule_expression_template or entry.mule_equivalent or "payload"
        if not parsed:
            return template
        _root, domain, field_path = parsed
        if field_path and domain == "JSON":
            if field_path.startswith("Data."):
                field_path = field_path[len("Data.") :]
            elif field_path == "Data":
                field_path = ""
        if field_path:
            return f"{template}.{field_path}"
        return template

    def get_validation_rule(self, rule_id: str) -> dict[str, str] | None:
        return self._validation_rules().get(rule_id)

    def _entries(self) -> dict[str, MessageTreeKnowledgeEntry]:
        if self._cache is None:
            self._cache = {}
            for record in self._loader.message_trees_raw.get("trees", []):
                entry = message_tree_entry_from_yaml(record)
                self._cache[entry.lookup_key] = entry
                for alias in entry.lookup_aliases:
                    self._cache[alias] = entry
        return self._cache

    def _validation_rules(self) -> dict[str, dict[str, str]]:
        if self._validation_catalog is None:
            self._validation_catalog = dict(self._loader.message_trees_raw.get("validation_rules", {}))
        return self._validation_catalog
