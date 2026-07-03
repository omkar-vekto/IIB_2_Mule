"""Analyze XSD and WSDL IR into reusable schema models."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from migration.iib.ir.iib_ir_models import MigrationProject, Schema, Service
from migration.iib.knowledge.schema_registry import SchemaKnowledgeRegistry
from migration.iib.schema.schema_models import (
    SchemaDocumentAnalysis,
    SchemaTypeInfo,
    WsdlOperationAnalysis,
    WsdlServiceAnalysis,
)


class SchemaAnalyzer:
    """Deterministic schema analysis from parsed IR."""

    def __init__(self, registry: SchemaKnowledgeRegistry | None = None) -> None:
        self._registry = registry or SchemaKnowledgeRegistry()

    def analyze_project(self, project: MigrationProject) -> tuple[list[SchemaDocumentAnalysis], list[WsdlServiceAnalysis]]:
        self._registry.index_schemas(project)
        shared_files = set(self._registry.shared_schemas(project))
        documents = self._group_schemas_by_file(project.schemas)
        analyses: list[SchemaDocumentAnalysis] = []
        for source_file, schemas in documents.items():
            analyses.append(self._analyze_document(source_file, schemas, shared_files, project))
        wsdl_analyses = [self._analyze_wsdl(service, project, shared_files) for service in project.services]
        return analyses, wsdl_analyses

    def _group_schemas_by_file(self, schemas: list[Schema]) -> dict[str, list[Schema]]:
        grouped: dict[str, list[Schema]] = defaultdict(list)
        for schema in schemas:
            key = schema.source_file or schema.name
            grouped[key].append(schema)
        return dict(grouped)

    def _analyze_document(
        self,
        source_file: str,
        schemas: list[Schema],
        shared_files: set[str],
        project: MigrationProject,
    ) -> SchemaDocumentAnalysis:
        first = schemas[0]
        restrictions = first.restrictions or {}
        for schema in schemas:
            candidate = schema.restrictions or {}
            if candidate.get("targetNamespace"):
                restrictions = candidate
                break
        namespaces = dict(restrictions.get("namespaces") or {})
        target_ns = str(restrictions.get("targetNamespace") or "")
        imports = [dict(item) for item in restrictions.get("imports", []) if isinstance(item, dict)]
        includes = [dict(item) for item in restrictions.get("includes", []) if isinstance(item, dict)]

        types: list[SchemaTypeInfo] = []
        type_names = {schema.name for schema in schemas}
        for schema in schemas:
            types.append(self._schema_type_info(schema, type_names))

        unresolved = []
        for imp in imports:
            ns = imp.get("namespace", "")
            loc = imp.get("schemaLocation", "")
            if ns and not self._registry.resolve_import(ns, loc, project):
                unresolved.append(f"{ns} ({loc})")

        circular = [t.name for t in types if t.is_recursive]
        issues: list[str] = []
        if not target_ns:
            issues.append("missing_namespace")
        issues.extend(f"broken_import:{item}" for item in unresolved)
        issues.extend(f"circular_reference:{name}" for name in circular)

        confidence = 0.95
        manual = False
        if unresolved:
            confidence -= 0.1
        if circular:
            confidence -= 0.05
            manual = True

        return SchemaDocumentAnalysis(
            name=Path(source_file).stem,
            source_file=source_file,
            target_namespace=target_ns,
            namespaces=namespaces,
            imports=imports,
            includes=includes,
            types=types,
            unresolved_imports=unresolved,
            circular_references=circular,
            shared=source_file in shared_files,
            confidence=max(confidence, 0.5),
            requires_manual_review=manual or bool(unresolved),
            validation_issues=issues,
        )

    def _schema_type_info(self, schema: Schema, all_names: set[str]) -> SchemaTypeInfo:
        restrictions = schema.restrictions or {}
        base = restrictions.get("restriction") or restrictions.get("base")
        extension = restrictions.get("extension")
        enums = restrictions.get("enum", [])
        if isinstance(enums, str):
            enums = [enums]
        fields = []
        for field in schema.fields:
            container = field.attributes.get("container")
            fields.append(
                {
                    "name": field.name,
                    "type": field.data_type,
                    "required": field.required,
                    "repeated": field.repeated,
                    "attribute": field.attributes.get("attribute", False),
                    "container": container,
                }
            )
        field_types = {str(field.data_type).split(":")[-1] for field in schema.fields}
        is_recursive = schema.name in field_types or schema.name in {
            str(extension or "").split(":")[-1],
            str(base or "").split(":")[-1],
        }
        return SchemaTypeInfo(
            name=schema.name,
            kind="simple" if schema.schema_type == "simple" else "complex",
            base_type=str(base) if base else None,
            extension_base=str(extension) if extension else None,
            restriction_base=str(restrictions.get("restriction")) if restrictions.get("restriction") else None,
            is_recursive=is_recursive,
            enumerations=list(enums) if isinstance(enums, list) else [],
            facets={k: str(v) for k, v in restrictions.items() if k not in {"enum", "namespaces", "imports", "includes", "targetNamespace"}},
            fields=fields,
            container=next((f["container"] for f in fields if f.get("container")), None),
            source_file=schema.source_file or "",
        )

    def _analyze_wsdl(
        self,
        service: Service,
        project: MigrationProject,
        shared_files: set[str],
    ) -> WsdlServiceAnalysis:
        operations = [
            WsdlOperationAnalysis(
                name=op.name,
                input_message=op.input_message,
                output_message=op.output_message,
                soap_action=op.soap_action,
                faults=list(op.faults),
                headers=list(op.headers),
                input_type=self._message_type(op.input_message),
                output_type=self._message_type(op.output_message),
            )
            for op in service.operations
        ]
        linked = []
        for ns in service.schemas:
            matches = self._registry.resolve_namespace(ns, project)
            linked.extend(sorted({schema.source_file for schema in matches if schema.source_file}))

        issues: list[str] = []
        if not operations:
            issues.append("missing_operations")
        if service.schemas and not linked:
            issues.append("missing_schema_link")
        for op in operations:
            if op.input_message and not op.input_type:
                issues.append(f"missing_messages:{op.name}:input")

        confidence = 0.9 if operations else 0.5
        if not linked and service.schemas:
            confidence -= 0.1

        return WsdlServiceAnalysis(
            name=service.name,
            source_file=service.source_file or "",
            target_namespace=service.namespace or "",
            ports=list(service.ports),
            bindings=list(service.bindings),
            schema_namespaces=list(service.schemas),
            operations=operations,
            linked_schema_files=sorted(set(linked)),
            shared=service.source_file in shared_files if service.source_file else False,
            confidence=max(confidence, 0.5),
            requires_manual_review=not operations or (bool(service.schemas) and not linked),
            validation_issues=issues,
        )

    def _message_type(self, message: str | None) -> str | None:
        if not message:
            return None
        if ":" in message:
            return message.split(":")[-1]
        return message
