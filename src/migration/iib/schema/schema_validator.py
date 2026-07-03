"""Validate schema analyses and generate actionable warnings."""
from __future__ import annotations

from migration.iib.knowledge.schema_registry import SchemaKnowledgeRegistry
from migration.iib.schema.schema_models import (
    SchemaDocumentAnalysis,
    SchemaMigrationResult,
    WsdlServiceAnalysis,
)


class SchemaValidator:
    def __init__(self, registry: SchemaKnowledgeRegistry | None = None) -> None:
        self._registry = registry or SchemaKnowledgeRegistry()

    def validate_migration(self, result: SchemaMigrationResult) -> SchemaMigrationResult:
        issues: list[str] = list(result.validation_issues)
        for doc in result.schema_analyses:
            issues.extend(self._validate_xsd(doc))
        for wsdl in result.wsdl_analyses:
            issues.extend(self._validate_wsdl(wsdl))
        result.validation_issues = sorted(set(issues))
        if any(issue.startswith("broken_import") or issue == "missing_operations" for issue in issues):
            result.confidence = min(result.confidence, 0.7)
            result.requires_manual_review = True
        return result

    def _validate_xsd(self, doc: SchemaDocumentAnalysis) -> list[str]:
        warnings: list[str] = []
        for code in doc.validation_issues:
            rule = self._registry.validation_rule("xsd", code.split(":")[0])
            if rule:
                warnings.append(f"xsd:{code}")
            else:
                warnings.append(f"xsd:{code}")
        for imp in doc.unresolved_imports:
            warnings.append(f"broken_import:{doc.name}:{imp}")
        for name in doc.circular_references:
            warnings.append(f"circular_reference:{doc.name}:{name}")
        if not doc.target_namespace:
            warnings.append(f"missing_namespace:{doc.name}")
        return warnings

    def _validate_wsdl(self, wsdl: WsdlServiceAnalysis) -> list[str]:
        warnings: list[str] = []
        for code in wsdl.validation_issues:
            warnings.append(f"wsdl:{wsdl.name}:{code}")
        if not wsdl.operations:
            warnings.append(f"missing_operations:{wsdl.name}")
        if wsdl.schema_namespaces and not wsdl.linked_schema_files:
            warnings.append(f"missing_schema_link:{wsdl.name}")
        return warnings
