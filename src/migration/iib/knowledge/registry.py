"""Central registry for all migration knowledge artifacts."""
from __future__ import annotations

from typing import TypeVar

from migration.iib.knowledge.adapters.palette_adapter import palette_entry_from_yaml
from migration.iib.knowledge.loader import KnowledgeLoader
from migration.iib.knowledge.models.base import ArtifactType, AutomationLevel, KnowledgeEntry
from migration.iib.knowledge.models.conversion_plan import ConversionPlan
from migration.iib.knowledge.models.extension import (
    BARKnowledgeEntry,
    ConnectorKnowledgeEntry,
    ESQLKnowledgeEntry,
    JavaKnowledgeEntry,
    RuntimeKnowledgeEntry,
    ValidationKnowledgeEntry,
    WSDLKnowledgeEntry,
    XSDKnowledgeEntry,
)
from migration.iib.knowledge.models.palette import PaletteKnowledgeEntry
from migration.iib.knowledge.java_api_registry import JavaApiRegistry
from migration.iib.knowledge.message_tree_registry import MessageTreeRegistry
from migration.iib.knowledge.models.message_tree import MessageTreeKnowledgeEntry
from migration.iib.knowledge.schema_registry import SchemaKnowledgeRegistry

T = TypeVar("T", bound=KnowledgeEntry)


class KnowledgeRegistry:
    """Single entry point for typed migration knowledge."""

    def __init__(self, loader: KnowledgeLoader | None = None) -> None:
        self._loader = loader or KnowledgeLoader()
        self._palette_cache: dict[str, PaletteKnowledgeEntry] | None = None
        self._message_tree_registry: MessageTreeRegistry | None = None
        self._java_api_registry: JavaApiRegistry | None = None
        self._schema_registry: SchemaKnowledgeRegistry | None = None
        self._custom_entries: dict[tuple[ArtifactType, str], KnowledgeEntry] = {}

    @property
    def loader(self) -> KnowledgeLoader:
        return self._loader

    def clear_cache(self) -> None:
        self._palette_cache = None
        if self._message_tree_registry is not None:
            self._message_tree_registry.clear_cache()
        self._message_tree_registry = None
        if self._java_api_registry is not None:
            self._java_api_registry.clear_cache()
        self._java_api_registry = None
        if self._schema_registry is not None:
            self._schema_registry.clear_cache()
        self._schema_registry = None

    @property
    def message_trees(self) -> MessageTreeRegistry:
        if self._message_tree_registry is None:
            self._message_tree_registry = MessageTreeRegistry(self._loader)
        return self._message_tree_registry

    @property
    def java_apis(self) -> JavaApiRegistry:
        if self._java_api_registry is None:
            self._java_api_registry = JavaApiRegistry(self._loader)
        return self._java_api_registry

    @property
    def schemas(self) -> SchemaKnowledgeRegistry:
        if self._schema_registry is None:
            self._schema_registry = SchemaKnowledgeRegistry(self._loader)
        return self._schema_registry

    def get_schema_knowledge(self, format_or_pattern: str):
        return self.schemas.dfdl_mrm_format(format_or_pattern) or self.schemas.xsd_pattern(format_or_pattern)

    def get_java_api(self, api_name: str) -> JavaKnowledgeEntry | None:
        return self.java_apis.get_api(api_name)

    def get_message_tree(self, tree_name: str, domain: str | None = None) -> MessageTreeKnowledgeEntry | None:
        return self.message_trees.get_tree(tree_name, domain)

    def resolve_message_tree_path(self, esql_path: str) -> MessageTreeKnowledgeEntry | None:
        return self.message_trees.resolve_path(esql_path)

    def register(self, entry: KnowledgeEntry) -> None:
        """Register a custom knowledge entry (extension point for future engines)."""
        self._custom_entries[(entry.artifact_type, entry.artifact_id)] = entry
        if entry.artifact_type == ArtifactType.PALETTE and isinstance(entry, PaletteKnowledgeEntry):
            if self._palette_cache is not None:
                self._palette_cache[entry.artifact_id] = entry

    def get(
        self,
        artifact_id: str,
        artifact_type: ArtifactType,
        *,
        version: str | None = None,
    ) -> KnowledgeEntry | None:
        custom = self._custom_entries.get((artifact_type, artifact_id))
        if custom and (version is None or custom.supports_version(version)):
            return custom

        if artifact_type == ArtifactType.PALETTE:
            return self.get_palette(artifact_id, version=version)

        if artifact_type == ArtifactType.MESSAGE_TREE:
            entry = self.get_message_tree(artifact_id)
            if entry and version and not entry.supports_version(version):
                return None
            return entry

        lookup = {
            ArtifactType.ESQL: self._get_esql_entry,
            ArtifactType.JAVA: self._get_java_entry,
            ArtifactType.XSD: self._get_xsd_entry,
            ArtifactType.WSDL: self._get_wsdl_entry,
            ArtifactType.VALIDATION: self._get_validation_entry,
            ArtifactType.CONNECTOR: self._get_connector_entry,
            ArtifactType.RUNTIME: self._get_runtime_entry,
            ArtifactType.BAR: self._get_bar_entry,
        }.get(artifact_type)
        if lookup is None:
            return None
        entry = lookup(artifact_id)
        if entry and version and not entry.supports_version(version):
            return None
        return entry

    def get_palette(self, iib_node: str, *, version: str | None = None) -> PaletteKnowledgeEntry | None:
        palette_map = self._palette_entries()
        entry = palette_map.get(iib_node)
        if entry is None:
            return None
        if version and not entry.supports_version(version):
            return None
        return entry

    def list_by_type(self, artifact_type: ArtifactType, *, version: str | None = None) -> list[KnowledgeEntry]:
        if artifact_type == ArtifactType.PALETTE:
            entries = list(self._palette_entries().values())
        else:
            entries = [
                entry
                for (entry_type, _), entry in self._custom_entries.items()
                if entry_type == artifact_type
            ]
        if version:
            return [entry for entry in entries if entry.supports_version(version)]
        return entries

    def list_palette(self, *, category: str | None = None, version: str | None = None) -> list[PaletteKnowledgeEntry]:
        entries = list(self._palette_entries().values())
        if category:
            entries = [entry for entry in entries if category in entry.categories]
        if version:
            entries = [entry for entry in entries if entry.supports_version(version)]
        return entries

    def create_conversion_plan(
        self,
        artifact_id: str,
        artifact_type: ArtifactType,
        *,
        plan_id: str | None = None,
    ) -> ConversionPlan:
        """Create an empty conversion plan scaffold for a future engine."""
        plan = ConversionPlan.empty(artifact_id, artifact_type, plan_id=plan_id)
        entry = self.get(artifact_id, artifact_type)
        if entry:
            plan.confidence = entry.confidence
            if entry.requires_manual_review():
                plan.add_review_item(
                    item_id=f"{artifact_id}:manual_review",
                    title=f"Manual review required for {entry.display_name}",
                    reason="Knowledge entry indicates partial or manual migration",
                    confidence=entry.confidence,
                    artifact_ref=artifact_id,
                )
        return plan

    def _palette_entries(self) -> dict[str, PaletteKnowledgeEntry]:
        if self._palette_cache is None:
            self._palette_cache = {}
            for record in self._loader.iib_nodes:
                entry = palette_entry_from_yaml(record)
                self._palette_cache[entry.artifact_id] = entry
            for key, entry in self._custom_entries.items():
                if key[0] == ArtifactType.PALETTE and isinstance(entry, PaletteKnowledgeEntry):
                    self._palette_cache[entry.artifact_id] = entry
        return self._palette_cache

    def _get_esql_entry(self, artifact_id: str) -> ESQLKnowledgeEntry | None:
        pattern = self._loader.get_esql_pattern(artifact_id)
        if not pattern:
            dw = self._loader.esql_to_dw(artifact_id)
            if not dw:
                return None
            return ESQLKnowledgeEntry(
                artifact_id=artifact_id,
                display_name=artifact_id,
                description="ESQL function mapping",
                mule_equivalent=dw,
                esql_construct=artifact_id,
            )
        return ESQLKnowledgeEntry(
            artifact_id=artifact_id,
            display_name=pattern.get("name", artifact_id),
            description=pattern.get("description", ""),
            esql_construct=pattern.get("pattern", ""),
            mule_equivalent=pattern.get("mule", ""),
        )

    def _get_java_entry(self, artifact_id: str) -> JavaKnowledgeEntry | None:
        custom = self._custom_entries.get((ArtifactType.JAVA, artifact_id))
        if isinstance(custom, JavaKnowledgeEntry):
            return custom
        return self.java_apis.get_api(artifact_id)

    def _get_xsd_entry(self, artifact_id: str) -> XSDKnowledgeEntry | None:
        custom = self._custom_entries.get((ArtifactType.XSD, artifact_id))
        if isinstance(custom, XSDKnowledgeEntry):
            return custom
        return self.schemas.xsd_pattern(artifact_id)

    def _get_wsdl_entry(self, artifact_id: str) -> WSDLKnowledgeEntry | None:
        custom = self._custom_entries.get((ArtifactType.WSDL, artifact_id))
        if isinstance(custom, WSDLKnowledgeEntry):
            return custom
        return self.schemas.wsdl_pattern(artifact_id)

    def _get_validation_entry(self, artifact_id: str) -> ValidationKnowledgeEntry | None:
        custom = self._custom_entries.get((ArtifactType.VALIDATION, artifact_id))
        if isinstance(custom, ValidationKnowledgeEntry):
            return custom
        return None

    def _get_connector_entry(self, artifact_id: str) -> ConnectorKnowledgeEntry | None:
        custom = self._custom_entries.get((ArtifactType.CONNECTOR, artifact_id))
        if isinstance(custom, ConnectorKnowledgeEntry):
            return custom
        conn = self._loader.iib_connectors.get(artifact_id.lower())
        if not conn:
            return None
        return ConnectorKnowledgeEntry(
            artifact_id=artifact_id,
            display_name=artifact_id,
            description=conn.get("description", ""),
            iib_connector_type=conn.get("iib_type", artifact_id),
            mule_connector=conn.get("mule_connector", ""),
            config_element=conn.get("config_element", ""),
            automation_level=AutomationLevel.FULL,
            confidence=0.9,
            metadata=conn,
        )

    def _get_runtime_entry(self, artifact_id: str) -> RuntimeKnowledgeEntry | None:
        for mode in self._loader.transaction_modes:
            if mode.get("iib_mode", "").lower() == artifact_id.lower():
                return RuntimeKnowledgeEntry(
                    artifact_id=artifact_id,
                    display_name=artifact_id,
                    description=mode.get("description", "Transaction mode mapping"),
                    runtime_feature=mode.get("iib_mode", artifact_id),
                    mule_feature=mode.get("mule_action", ""),
                    confidence=0.95,
                )
        custom = self._custom_entries.get((ArtifactType.RUNTIME, artifact_id))
        if isinstance(custom, RuntimeKnowledgeEntry):
            return custom
        return None

    def _get_bar_entry(self, artifact_id: str) -> BARKnowledgeEntry | None:
        custom = self._custom_entries.get((ArtifactType.BAR, artifact_id))
        if isinstance(custom, BARKnowledgeEntry):
            return custom
        return None
