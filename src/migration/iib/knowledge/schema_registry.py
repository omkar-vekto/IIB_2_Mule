"""Schema and API knowledge registry with namespace resolution."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from migration.iib.knowledge.adapters.schema_adapter import (
    dfdl_mrm_knowledge_from_yaml,
    wsdl_knowledge_from_yaml,
    xsd_knowledge_from_yaml,
)
from migration.iib.knowledge.models.schema_knowledge import (
    DfdlMrmKnowledgeEntry,
    WSDLKnowledgeEntry,
    XSDKnowledgeEntry,
)

if TYPE_CHECKING:
    from migration.iib.ir.iib_ir_models import MigrationProject, Schema, Service
    from migration.iib.knowledge.loader import KnowledgeLoader


class SchemaKnowledgeRegistry:
    """Registry for XSD, WSDL, and DFDL/MRM migration knowledge."""

    def __init__(self, loader: "KnowledgeLoader | None" = None) -> None:
        if loader is None:
            from migration.iib.knowledge.loader import KnowledgeLoader

            loader = KnowledgeLoader()
        self._loader = loader
        self._xsd_patterns: list[XSDKnowledgeEntry] | None = None
        self._wsdl_patterns: dict[str, WSDLKnowledgeEntry] | None = None
        self._dfdl_mrm: dict[str, DfdlMrmKnowledgeEntry] | None = None
        self._namespace_index: dict[str, list[Schema]] | None = None
        self._file_index: dict[str, list[Schema]] | None = None

    @property
    def loader(self) -> "KnowledgeLoader":
        return self._loader

    def clear_cache(self) -> None:
        self._xsd_patterns = None
        self._wsdl_patterns = None
        self._dfdl_mrm = None
        self._namespace_index = None
        self._file_index = None

    def type_mapping(self, xsd_type: str) -> str:
        mappings = self._loader.xsd_schemas_raw.get("type_mappings", {})
        return mappings.get(xsd_type, mappings.get(xsd_type.split(":")[-1], xsd_type))

    def xsd_pattern(self, pattern: str) -> XSDKnowledgeEntry | None:
        for entry in self._xsd_patterns_list():
            if entry.schema_type == pattern:
                return entry
        return None

    def wsdl_pattern(self, iib_node: str) -> WSDLKnowledgeEntry | None:
        return self._wsdl_patterns_map().get(iib_node)

    def dfdl_mrm_format(self, format_type: str) -> DfdlMrmKnowledgeEntry | None:
        return self._dfdl_mrm_map().get(format_type.upper())

    def validation_rule(self, category: str, rule_id: str) -> dict[str, str] | None:
        raw = self._loader.xsd_schemas_raw if category == "xsd" else self._loader.wsdl_services_raw
        rules = raw.get("validation_rules", {})
        rule = rules.get(rule_id)
        return dict(rule) if isinstance(rule, dict) else None

    def index_schemas(self, project: MigrationProject) -> None:
        self._namespace_index = {}
        self._file_index = {}
        for schema in project.schemas:
            ns = str(schema.restrictions.get("targetNamespace") or "")
            if ns:
                self._namespace_index.setdefault(ns, []).append(schema)
            if schema.source_file:
                self._file_index.setdefault(schema.source_file, []).append(schema)

    def resolve_namespace(self, namespace: str, project: MigrationProject) -> list[Schema]:
        if self._namespace_index is None:
            self.index_schemas(project)
        return list(self._namespace_index.get(namespace, []))

    def resolve_import(self, namespace: str, schema_location: str, project: MigrationProject) -> list[Schema]:
        if schema_location:
            path = schema_location.split("/")[-1]
            for source_file, schemas in (self._file_index or {}).items():
                if source_file.endswith(path) or Path(source_file).name == path:
                    return list(schemas)
        return self.resolve_namespace(namespace, project)

    def find_wsdl_for_file(self, project: MigrationProject, wsdl_file: str) -> Service | None:
        hint = Path(wsdl_file).stem.lower()
        for service in project.services:
            if not service.source_file:
                continue
            if hint in Path(service.source_file).stem.lower() or hint in service.name.lower():
                return service
        return None

    def shared_schemas(self, project: MigrationProject) -> list[str]:
        if self._file_index is None:
            self.index_schemas(project)
        shared: list[str] = []
        for source_file, schemas in (self._file_index or {}).items():
            if len(schemas) > 1:
                shared.append(source_file)
        graph = project.project_graph
        if graph:
            for asset in graph.shared_assets:
                if asset.kind == "shared_schema":
                    shared.append(asset.name)
        return sorted(set(shared))

    def _xsd_patterns_list(self) -> list[XSDKnowledgeEntry]:
        if self._xsd_patterns is None:
            self._xsd_patterns = [
                xsd_knowledge_from_yaml(record)
                for record in self._loader.xsd_schemas_raw.get("complex_patterns", [])
            ]
        return self._xsd_patterns

    def _wsdl_patterns_map(self) -> dict[str, WSDLKnowledgeEntry]:
        if self._wsdl_patterns is None:
            self._wsdl_patterns = {}
            patterns = self._loader.wsdl_services_raw.get("service_patterns", [])
            if isinstance(patterns, dict):
                patterns = list(patterns.values())
            for record in patterns:
                if not isinstance(record, dict):
                    continue
                entry = wsdl_knowledge_from_yaml(record)
                if entry.service_pattern:
                    self._wsdl_patterns[entry.service_pattern] = entry
        return self._wsdl_patterns

    def _dfdl_mrm_map(self) -> dict[str, DfdlMrmKnowledgeEntry]:
        if self._dfdl_mrm is None:
            self._dfdl_mrm = {}
            for format_type, record in self._loader.dfdl_mrm_raw.get("formats", {}).items():
                self._dfdl_mrm[format_type.upper()] = dfdl_mrm_knowledge_from_yaml(format_type, record)
        return self._dfdl_mrm
