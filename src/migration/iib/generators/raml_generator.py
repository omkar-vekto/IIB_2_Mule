from __future__ import annotations

from migration.iib.ir.iib_ir_models import MigrationProject, Schema


class RAMLGenerator:
    def generate(self, project: MigrationProject) -> str:
        lines = [
            "#%RAML 1.0",
            f"title: {project.name} API",
            "version: v1",
            "baseUri: /api",
            "mediaType: application/json",
            "uses:",
            "  types: library.raml",
            "types:",
            "  GenericPayload: object",
        ]
        for service in project.services:
            for operation in service.operations:
                path = f"/{operation.name}"
                lines.extend(
                    [
                        f"{path}:",
                        "  post:",
                        f"    displayName: {operation.name}",
                        "    body:",
                        "      application/json:",
                        "        type: GenericPayload",
                        "    responses:",
                        "      200:",
                        "        body:",
                        "          application/json:",
                        "            type: GenericPayload",
                    ]
                )
        if not project.services:
            lines.extend(["/health:", "  get:", "    responses:", "      200:", "        body:", "          application/json:"])
        return "\n".join(lines) + "\n"

    def generate_artifacts(self, project: MigrationProject) -> dict[str, str]:
        artifacts = {"src/main/resources/api/api.raml": self.generate(project)}
        library_lines = ["#%RAML 1.0 Library", "types:"]
        for schema in project.schemas:
            type_file = f"types/{schema.name}.raml"
            library_lines.append(f"  {schema.name}: !include {type_file}")
            artifacts[f"src/main/resources/api/{type_file}"] = "\n".join(["#%RAML 1.0 DataType", *self._schema(schema, indent="")]) + "\n"
            artifacts[f"src/main/resources/api/examples/{schema.name}.json"] = self._example(schema)
        if not project.schemas:
            library_lines.append("  GenericPayload: object")
        artifacts["src/main/resources/api/library.raml"] = "\n".join(library_lines) + "\n"
        return artifacts

    def _schema(self, schema: Schema, indent: str = "  ") -> list[str]:
        lines = [f"{indent}{schema.name}:"]
        if schema.schema_type == "simple":
            lines.append(f"{indent}  type: {schema.restrictions.get('base', 'string')}")
            if "enum" in schema.restrictions:
                lines.append(f"{indent}  enum:")
                lines.extend(f"{indent}    - {value}" for value in schema.restrictions["enum"])
            return lines
        lines.extend([f"{indent}  type: object", f"{indent}  properties:"])
        if not schema.fields:
            lines.append(f"{indent}    value?: string")
        for field in schema.fields:
            suffix = "" if field.required else "?"
            data_type = f"{field.data_type}[]" if field.repeated else field.data_type
            lines.append(f"{indent}    {field.name}{suffix}: {data_type}")
        return lines

    def _example(self, schema: Schema) -> str:
        import json

        if schema.schema_type == "simple":
            value = schema.restrictions.get("enum", ["example"])
            return json.dumps(value[0] if isinstance(value, list) else "example", indent=2) + "\n"
        sample = {}
        for field in schema.fields:
            value: object = 1 if field.data_type in {"integer", "number"} else True if field.data_type == "boolean" else "example"
            sample[field.name] = [value] if field.repeated else value
        return json.dumps(sample or {"value": "example"}, indent=2) + "\n"
