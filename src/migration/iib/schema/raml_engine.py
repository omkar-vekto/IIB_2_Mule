"""XSD → RAML asset generation engine."""
from __future__ import annotations

import json

from migration.iib.knowledge.schema_registry import SchemaKnowledgeRegistry
from migration.iib.schema.schema_models import SchemaDocumentAnalysis, SchemaTypeInfo


class RamlGenerationEngine:
    """Generate reusable RAML libraries, types, traits, and examples from XSD analysis."""

    def __init__(self, registry: SchemaKnowledgeRegistry | None = None) -> None:
        self._registry = registry or SchemaKnowledgeRegistry()
        defaults = self._registry.loader.xsd_schemas_raw.get("raml_defaults", {})
        self._library_path = defaults.get("library_file", "src/main/resources/api/library.raml")
        self._types_dir = defaults.get("types_dir", "src/main/resources/api/types")
        self._examples_dir = defaults.get("examples_dir", "src/main/resources/api/examples")

    def generate(self, analyses: list[SchemaDocumentAnalysis], *, project_name: str = "API") -> dict[str, str]:
        artifacts: dict[str, str] = {}
        library_lines = ["#%RAML 1.0 Library", "types:"]
        api_lines = [
            "#%RAML 1.0",
            f"title: {project_name} API",
            "version: v1",
            "baseUri: /api",
            "mediaType: application/json",
            "uses:",
            "  types: library.raml",
        ]

        for doc in analyses:
            for type_info in doc.types:
                type_path = f"{self._types_dir}/{type_info.name}.raml"
                library_lines.append(f"  {type_info.name}: !include types/{type_info.name}.raml")
                artifacts[type_path] = self._type_file(type_info, doc)
                artifacts[f"{self._examples_dir}/{type_info.name}.json"] = self._example(type_info)

        if len(library_lines) == 2:
            library_lines.append("  GenericPayload: object")
            api_lines.extend(["types:", "  GenericPayload: object"])
        else:
            api_lines.append("types:")
            api_lines.append("  GenericPayload: object")

        artifacts[self._library_path] = "\n".join(library_lines) + "\n"
        artifacts["src/main/resources/api/api.raml"] = "\n".join(api_lines) + "\n"
        return artifacts

    def _type_file(self, type_info: SchemaTypeInfo, doc: SchemaDocumentAnalysis) -> str:
        lines = ["#%RAML 1.0 DataType"]
        if doc.target_namespace:
            lines.append(f"# namespace: {doc.target_namespace}")
        lines.append(f"{type_info.name}:")
        if type_info.kind == "simple":
            base = self._registry.type_mapping(type_info.restriction_base or type_info.base_type or "string")
            lines.append(f"  type: {base}")
            if type_info.enumerations:
                lines.append("  enum:")
                lines.extend(f"    - {value}" for value in type_info.enumerations)
            for facet, value in type_info.facets.items():
                if facet in {"minLength", "maxLength", "pattern", "minimum", "maximum"}:
                    lines.append(f"  {facet}: {value}")
            return "\n".join(lines) + "\n"

        if type_info.extension_base:
            parent = type_info.extension_base.split(":")[-1]
            lines.append(f"  type: {parent}")
        else:
            lines.append("  type: object")

        if type_info.container == "choice":
            lines.append("  (# Choice container — union semantics may require manual review)")

        lines.append("  properties:")
        if not type_info.fields:
            lines.append("    value?: string")
        for field in type_info.fields:
            suffix = "" if field.get("required") else "?"
            data_type = self._registry.type_mapping(str(field.get("type", "string")))
            if field.get("repeated"):
                data_type = f"{data_type}[]"
            if field.get("attribute"):
                lines.append(f"    ({field['name']}){suffix}: {data_type}")
            else:
                lines.append(f"    {field['name']}{suffix}: {data_type}")
        return "\n".join(lines) + "\n"

    def _example(self, type_info: SchemaTypeInfo) -> str:
        if type_info.enumerations:
            return json.dumps(type_info.enumerations[0], indent=2) + "\n"
        sample: dict[str, object] = {}
        for field in type_info.fields:
            dtype = str(field.get("type", "string"))
            value: object = 1 if dtype in {"integer", "number"} else True if dtype == "boolean" else "example"
            sample[str(field["name"])] = [value] if field.get("repeated") else value
        return json.dumps(sample or {"value": "example"}, indent=2) + "\n"
