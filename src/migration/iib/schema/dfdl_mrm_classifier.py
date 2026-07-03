"""Classify DFDL and MRM assets for migration."""
from __future__ import annotations

from migration.iib.ir.iib_ir_models import MigrationProject
from migration.iib.knowledge.schema_registry import SchemaKnowledgeRegistry
from migration.iib.schema.schema_models import DfdlMrmClassification


class DfdlMrmClassifier:
    def __init__(self, registry: SchemaKnowledgeRegistry | None = None) -> None:
        self._registry = registry or SchemaKnowledgeRegistry()

    def classify_project(self, project: MigrationProject) -> list[DfdlMrmClassification]:
        results: list[DfdlMrmClassification] = []
        seen: set[str] = set()

        for path in project.source_files:
            suffix = path.lower().split(".")[-1] if "." in path else ""
            ext_map = self._registry.loader.dfdl_mrm_raw.get("file_extensions", {})
            format_type = ext_map.get(suffix)
            if format_type and format_type not in seen:
                entry = self._registry.dfdl_mrm_format(format_type)
                if entry:
                    results.append(self._from_entry(entry, path))
                    seen.add(format_type)

        graph = project.project_graph
        if graph:
            for artifact in graph.artifacts:
                if artifact.kind in {"dfdl", "mrm"} and artifact.name not in seen:
                    fmt = artifact.kind.upper()
                    entry = self._registry.dfdl_mrm_format(fmt)
                    if entry:
                        results.append(self._from_entry(entry, artifact.source_file or artifact.name))
                        seen.add(artifact.name)

        for transformation in project.transformations:
            for module in transformation.esql_modules:
                for statement in module.statements:
                    text = (statement.text or "").upper()
                    if "DFDL" in text and "DFDL" not in seen:
                        entry = self._registry.dfdl_mrm_format("DFDL")
                        if entry:
                            results.append(self._from_entry(entry, module.source_file or transformation.source_file or ""))
                            seen.add("DFDL")
                    if "MRM" in text and "MRM" not in seen:
                        entry = self._registry.dfdl_mrm_format("MRM")
                        if entry:
                            results.append(self._from_entry(entry, module.source_file or transformation.source_file or ""))
                            seen.add("MRM")

        return results

    def _from_entry(self, entry, source_hint: str) -> DfdlMrmClassification:
        return DfdlMrmClassification(
            format_type=entry.format_type,
            source_hint=source_hint,
            migration_status=entry.migration_status,
            recommendation=entry.recommendation,
            mule_equivalent=entry.mule_equivalent,
            confidence=entry.confidence,
            requires_manual_review=entry.requires_manual_review(),
        )
