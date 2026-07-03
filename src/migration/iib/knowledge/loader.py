"""Knowledge base loader – single source of truth for all IIB→Mule mappings.

All agents and generators must use this loader instead of hardcoded mappings.
"""
from __future__ import annotations

import functools
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

if TYPE_CHECKING:
    from migration.iib.knowledge.models.palette import PaletteKnowledgeEntry
    from migration.iib.knowledge.registry import KnowledgeRegistry

_KNOWLEDGE_ROOT = Path(__file__).resolve().parents[4] / "knowledge"


@functools.lru_cache(maxsize=None)
def _load_yaml(path: Path) -> Any:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


class KnowledgeLoader:
    """Loads and caches all YAML knowledge base files."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root or _KNOWLEDGE_ROOT
        self._registry: KnowledgeRegistry | None = None

    @property
    def registry(self) -> "KnowledgeRegistry":
        """Typed knowledge registry backed by this loader (lazy, cached)."""
        if self._registry is None:
            from migration.iib.knowledge.registry import KnowledgeRegistry

            self._registry = KnowledgeRegistry(self)
        return self._registry

    def get_palette_knowledge(self, iib_node_name: str) -> "PaletteKnowledgeEntry | None":
        """Return typed palette knowledge for an IBM node (new API, backward compatible)."""
        return self.registry.get_palette(iib_node_name)

    # ------------------------------------------------------------------
    # IIB nodes
    # ------------------------------------------------------------------
    @functools.cached_property
    def iib_nodes(self) -> list[dict]:
        data = _load_yaml(self._root / "iib" / "nodes.yaml")
        return data.get("nodes", [])

    @functools.cached_property
    def _node_map(self) -> dict[str, dict]:
        return {n["iib_node"]: n for n in self.iib_nodes}

    def get_node(self, iib_node_name: str) -> dict | None:
        return self._node_map.get(iib_node_name)

    def get_mule_equivalent(self, iib_node_name: str) -> str:
        node = self.get_node(iib_node_name)
        return node["mule_equivalent"] if node else "logger"

    def get_automation_level(self, iib_node_name: str) -> str:
        node = self.get_node(iib_node_name)
        return node.get("automation_level", "NONE") if node else "NONE"

    def is_automatable(self, iib_node_name: str) -> bool:
        node = self.get_node(iib_node_name)
        return bool(node and node.get("automatable", False))

    def get_mule_connector(self, iib_node_name: str) -> str | None:
        node = self.get_node(iib_node_name)
        return node.get("mule_connector") if node else None

    def get_mule_config_ref(self, iib_node_name: str) -> str | None:
        node = self.get_node(iib_node_name)
        return node.get("mule_config_ref") if node else None

    def get_migration_pattern(self, iib_node_name: str) -> str | None:
        node = self.get_node(iib_node_name)
        return node.get("migration_pattern") if node else None

    def nodes_by_category(self, category: str) -> list[dict]:
        return [n for n in self.iib_nodes if n.get("category") == category]

    # ------------------------------------------------------------------
    # ESQL functions
    # ------------------------------------------------------------------
    @functools.cached_property
    def esql_functions_raw(self) -> dict:
        return _load_yaml(self._root / "iib" / "esql_functions.yaml")

    @functools.cached_property
    def _esql_dw_map(self) -> dict[str, str]:
        result: dict[str, str] = {}
        for section, entries in self.esql_functions_raw.items():
            if isinstance(entries, list):
                for entry in entries:
                    esql_key = entry.get("esql", "")
                    # Extract function name from signature like "SUBSTRING(..."
                    func_name = esql_key.split("(")[0].strip().upper()
                    if func_name:
                        result[func_name] = entry.get("dw", "")
        return result

    def esql_to_dw(self, esql_func: str) -> str | None:
        """Return DataWeave equivalent for a given ESQL function name."""
        return self._esql_dw_map.get(esql_func.upper())

    @functools.cached_property
    def esql_env_refs(self) -> list[dict]:
        return self.esql_functions_raw.get("environment_references", [])

    def resolve_env_ref(self, esql_path: str) -> str:
        """Translate an IIB tree path (e.g. InputRoot.JSON.Data) to a DW expression."""
        registry = self.registry.message_trees
        if registry:
            return registry.mule_expression(esql_path)
        refs = {e["esql"]: e["dw"] for e in self.esql_env_refs}
        for key, dw in refs.items():
            if esql_path.startswith(key):
                remainder = esql_path[len(key):]
                if remainder:
                    return dw + remainder
                return dw
        return "payload"

    # ------------------------------------------------------------------
    # Message trees
    # ------------------------------------------------------------------
    @functools.cached_property
    def message_trees_raw(self) -> dict:
        return _load_yaml(self._root / "iib" / "message_trees.yaml")

    @property
    def message_trees(self) -> "MessageTreeRegistry":
        from migration.iib.knowledge.message_tree_registry import MessageTreeRegistry

        return MessageTreeRegistry(self)

    # ------------------------------------------------------------------
    # Java APIs
    # ------------------------------------------------------------------
    @functools.cached_property
    def java_apis_raw(self) -> dict:
        return _load_yaml(self._root / "iib" / "java_apis.yaml")

    @property
    def java_apis(self) -> "JavaApiRegistry":
        from migration.iib.knowledge.java_api_registry import JavaApiRegistry

        return JavaApiRegistry(self)

    @functools.cached_property
    def project_intelligence_raw(self) -> dict:
        return _load_yaml(self._root / "iib" / "project_intelligence.yaml")

    # ------------------------------------------------------------------
    # Schema / API knowledge
    # ------------------------------------------------------------------
    @functools.cached_property
    def xsd_schemas_raw(self) -> dict:
        return _load_yaml(self._root / "iib" / "xsd_schemas.yaml")

    @functools.cached_property
    def wsdl_services_raw(self) -> dict:
        return _load_yaml(self._root / "iib" / "wsdl_services.yaml")

    @functools.cached_property
    def dfdl_mrm_raw(self) -> dict:
        return _load_yaml(self._root / "iib" / "dfdl_mrm.yaml")

    @property
    def schema_knowledge(self) -> "SchemaKnowledgeRegistry":
        from migration.iib.knowledge.schema_registry import SchemaKnowledgeRegistry

        return SchemaKnowledgeRegistry(self)

    # ------------------------------------------------------------------
    # ESQL patterns
    # ------------------------------------------------------------------
    @functools.cached_property
    def esql_patterns(self) -> list[dict]:
        data = _load_yaml(self._root / "iib" / "esql_patterns.yaml")
        return data.get("patterns", [])

    def get_esql_pattern(self, name: str) -> dict | None:
        return next((p for p in self.esql_patterns if p["name"] == name), None)

    # ------------------------------------------------------------------
    # Connectors
    # ------------------------------------------------------------------
    @functools.cached_property
    def iib_connectors(self) -> dict:
        return _load_yaml(self._root / "iib" / "iib_connectors.yaml").get("connectors", {})

    def get_connector_pom(self, connector_type: str) -> dict | None:
        """Return Maven POM artifact info for a connector type."""
        conn = self.iib_connectors.get(connector_type.lower())
        if not conn:
            return None
        return {
            "groupId": conn.get("mule_group_id", ""),
            "artifactId": conn.get("mule_artifact_id", ""),
            "version": conn.get("mule_version", ""),
            "classifier": conn.get("mule_classifier", "mule-plugin"),
        }

    def get_db_driver(self, db_type: str) -> dict | None:
        """Return JDBC driver POM info for a DB type."""
        db_conn = self.iib_connectors.get("database", {})
        drivers = db_conn.get("db_drivers", {})
        return drivers.get(db_type.lower())

    # ------------------------------------------------------------------
    # Mule components
    # ------------------------------------------------------------------
    @functools.cached_property
    def mule_components(self) -> list[dict]:
        data = _load_yaml(self._root / "mule" / "mule_components.yaml")
        return data.get("core_components", [])

    def get_mule_component(self, name: str) -> dict | None:
        return next((c for c in self.mule_components if c["name"] == name), None)

    # ------------------------------------------------------------------
    # Mule connector templates
    # ------------------------------------------------------------------
    @functools.cached_property
    def mule_connector_templates(self) -> dict:
        return _load_yaml(self._root / "mule" / "connectors.yaml").get("connectors", {})

    def get_connector_template(self, connector_name: str, template_key: str) -> str:
        conn = self.mule_connector_templates.get(connector_name, {})
        return conn.get(template_key, "")

    def get_connector_namespace(self, connector_name: str) -> tuple[str, str, str]:
        """Return (namespace_prefix, namespace_url, schema_location) for a connector."""
        conn = self.mule_connector_templates.get(connector_name, {})
        prefix = conn.get("namespace", connector_name)
        url = conn.get("namespace_url", "")
        loc = conn.get("schema_location", "")
        return prefix, url, loc

    # ------------------------------------------------------------------
    # DataWeave functions
    # ------------------------------------------------------------------
    @functools.cached_property
    def dw_functions(self) -> list[dict]:
        data = _load_yaml(self._root / "mule" / "dw_functions.yaml")
        return data.get("core_functions", [])

    def get_dw_function(self, name: str) -> dict | None:
        return next((f for f in self.dw_functions if f["name"] == name), None)

    def get_dw_output_format(self, format_name: str) -> dict | None:
        data = _load_yaml(self._root / "mule" / "dw_functions.yaml")
        return data.get("output_formats", {}).get(format_name)

    # ------------------------------------------------------------------
    # Error mappings
    # ------------------------------------------------------------------
    @functools.cached_property
    def error_mapping(self) -> dict:
        return _load_yaml(self._root / "mule" / "error_mapping.yaml")

    def get_error_handler_pattern(self, pattern_name: str) -> str:
        patterns = self.error_mapping.get("error_handler_patterns", {})
        return patterns.get(pattern_name, "")

    def get_iib_exception_mule_error(self, bip_code: str) -> str:
        for mapping in self.error_mapping.get("iib_to_mule_exception_mapping", []):
            if mapping.get("iib_exception") == bip_code:
                return mapping.get("mule_error", "APP:UNKNOWN_ERROR")
        return "APP:UNKNOWN_ERROR"

    # ------------------------------------------------------------------
    # Transaction mapping
    # ------------------------------------------------------------------
    @functools.cached_property
    def transaction_modes(self) -> list[dict]:
        data = _load_yaml(self._root / "iib" / "transactions.yaml")
        return data.get("transaction_modes", [])

    def get_transaction_action(self, iib_mode: str) -> str:
        for t in self.transaction_modes:
            if t.get("iib_mode", "").lower() == iib_mode.lower():
                return t.get("mule_action", "NONE")
        return "NONE"

    # ------------------------------------------------------------------
    # Automation analysis
    # ------------------------------------------------------------------
    def automation_stats(self, node_kinds: list[str]) -> dict:
        total = len(node_kinds)
        auto = sum(1 for k in node_kinds if self.is_automatable(k))
        return {
            "total": total,
            "automatable": auto,
            "manual": total - auto,
            "percentage": round(auto / total * 100, 1) if total else 0.0,
        }
