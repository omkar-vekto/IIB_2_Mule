"""Split one IIB Compute ESQL routine into multiple Mule 4 processors."""
from __future__ import annotations

from dataclasses import dataclass, field
from xml.sax.saxutils import escape

from migration.iib.generators.compute_classifier import (
    attach_compute_graph,
    classify_sql,
    environment_variable_name,
    extract_throw_message,
    is_environment_assignment,
    is_error_routing_if,
    is_output_mapping,
    is_passthru_expression,
    parameterize_sql,
    parse_passthru,
    select_result_expression,
)
from migration.iib.generators.dataweave_generator import DataWeaveGenerator
from migration.iib.generators.esql_resolver import ESQLResolver
from migration.iib.generators.mule_names import MuleNames
from migration.iib.ir.iib_ir_models import (
    ComputeSemanticOperation,
    ESQLStatement,
    MigrationProject,
    Node,
    ProcessorType,
)


@dataclass
class ComputeProcessorResult:
    xml_lines: list[str] = field(default_factory=list)
    dwl_files: dict[str, str] = field(default_factory=dict)


class ComputeProcessorGenerator:
    def __init__(self) -> None:
        self._dw = DataWeaveGenerator()

    def generate(self, node: Node, project: MigrationProject) -> ComputeProcessorResult:
        result = ComputeProcessorResult()
        graph = node.compute_graph
        if graph is None or not graph.operations:
            graph = attach_compute_graph(node, project)

        names = MuleNames(project)
        safe_name = MuleNames.safe(node.name or "compute")
        doc_name = escape(node.name or "Compute")
        mapping_index = 0

        for operation in graph.operations:
            lines, dwl = self._render_operation(operation, names, safe_name, doc_name, mapping_index)
            if dwl:
                result.dwl_files.update(dwl)
                if operation.processor_type == ProcessorType.TRANSFORM.value:
                    mapping_index += 1
            result.xml_lines.extend(lines)

        if not result.xml_lines:
            dwl_name = f"{safe_name}.dwl"
            result.dwl_files[dwl_name] = "%dw 2.0\noutput application/json\n---\npayload\n"
            result.xml_lines = [
                f'<ee:transform doc:name="{doc_name}">',
                "  <ee:message>",
                f'    <ee:set-payload resource="classpath:dwl/{dwl_name}"/>',
                "  </ee:message>",
                "</ee:transform>",
            ]
        return result

    def _render_operation(
        self,
        operation: ComputeSemanticOperation,
        names: MuleNames,
        safe_name: str,
        doc_name: str,
        mapping_index: int,
    ) -> tuple[list[str], dict[str, str]]:
        processor = operation.processor_type
        metadata = operation.metadata or {}

        if processor == ProcessorType.SET_VARIABLE.value:
            var_name = metadata.get("variable_name", operation.target or "var")
            value = metadata.get("value_expression", operation.expression or "payload")
            return [self._set_variable_xml(var_name, value, doc_name)], {}

        if processor == ProcessorType.TRANSFORM.value:
            statements = metadata.get("statements")
            if statements:
                output_type = metadata.get("output_type") or self._dw.infer_output_type(statements)
                dwl_name = f"{safe_name}.dwl" if mapping_index == 0 else f"{safe_name}_{mapping_index}.dwl"
                dwl_content = self._dw.generate_mapping_from_statements(statements, output_type=output_type)
                label = mapping_index + 1
                return (
                    [
                        f'<ee:transform doc:name="{doc_name} map {label}">',
                        "  <ee:message>",
                        f'    <ee:set-payload resource="classpath:dwl/{dwl_name}"/>',
                        "  </ee:message>",
                        "</ee:transform>",
                    ],
                    {dwl_name: dwl_content},
                )
            dwl_name = f"{safe_name}.dwl"
            return (
                [
                    f'<ee:transform doc:name="{doc_name}">',
                    "  <ee:message>",
                    f'    <ee:set-payload resource="classpath:dwl/{dwl_name}"/>',
                    "  </ee:message>",
                    "</ee:transform>",
                ],
                {dwl_name: "%dw 2.0\noutput application/json\n---\npayload\n"},
            )

        if processor in {
            ProcessorType.DB_SELECT.value,
            ProcessorType.DB_INSERT.value,
            ProcessorType.DB_UPDATE.value,
            ProcessorType.DB_STORED_PROCEDURE.value,
        }:
            sql_operation = metadata.get("sql_operation", "select")
            sql_text = metadata.get("sql", "")
            params = metadata.get("params", [])
            return self._db_operation_xml(sql_operation, sql_text, params, names, doc_name), {}

        if processor == ProcessorType.RAISE_ERROR.value:
            message = metadata.get("message") or extract_throw_message(operation.expression or "")
            expression = operation.expression or ""
            error_type = "MIGRATION:BUSINESS_ERROR"
            if "USER EXCEPTION" in expression.upper():
                error_type = "MIGRATION:USER_EXCEPTION"
            return [
                f'<raise-error type="{error_type}" description="{escape(message)}" doc:name="{doc_name} throw"/>',
            ], {}

        if processor == ProcessorType.CHOICE.value:
            statement = metadata.get("statement")
            if statement and metadata.get("error_routing"):
                return self._choice_raise_error_xml(statement, doc_name), {}
            if statement:
                return self._choice_routing_xml(statement, doc_name), {}
            return [f'<!-- choice operation {operation.operation_id}: no statement metadata -->'], {}

        if processor == ProcessorType.LOGGER.value:
            message = metadata.get("message", operation.source_text or "TRACE")
            return [
                f'<logger level="INFO" message="#[{escape(message)}]" doc:name="{doc_name} trace"/>',
            ], {}

        if processor == ProcessorType.JAVA_INVOKE.value:
            java_ref = metadata.get("java_reference", operation.expression or "")
            return [
                f'<!-- java:invoke-static: {escape(java_ref[:120])} -->',
                f'<logger level="WARN" message="Java compute requires manual migration: {escape(java_ref[:80])}" doc:name="{doc_name} java"/>',
            ], {}

        if processor in {ProcessorType.HTTP_REQUEST.value, ProcessorType.MQ_PUBLISH.value}:
            expr = metadata.get("transport_expression", operation.expression or "")
            return [
                f'<!-- transport: {processor} requires manual connector config -->',
                f'<logger level="WARN" message="Transport call requires manual migration: {escape(expr[:80])}" doc:name="{doc_name} transport"/>',
            ], {}

        if processor in {ProcessorType.FLOW_REF.value, ProcessorType.SUBFLOW_CALL.value}:
            callee = metadata.get("callee", metadata.get("terminal", ""))
            propagate = metadata.get("propagate_expression", operation.expression or "")
            label = "PROPAGATE" if processor == ProcessorType.FLOW_REF.value else "CALL"
            detail = propagate[:80] if propagate else callee
            return [
                f'<!-- {label}: {escape(detail)} -->',
                f'<logger level="INFO" message="{label}: {escape(detail)}" doc:name="{doc_name} {label.lower()}"/>',
            ], {}

        return [f'<!-- unhandled processor type: {processor} -->'], {}

    def render_from_planned_operation(
        self,
        operation: ComputeSemanticOperation,
        *,
        names: MuleNames,
        safe_name: str,
        doc_name: str,
        mapping_index: int,
    ) -> tuple[list[str], dict[str, str]]:
        """Render a compute operation (used by ConversionPlanRenderer)."""
        return self._render_operation(operation, names, safe_name, doc_name, mapping_index)

    def _set_variable_xml(self, variable_name: str, value_expression: str, doc_name: str) -> str:
        return (
            f'<set-variable variableName="{escape(variable_name)}" '
            f'value="#[{value_expression}]" doc:name="{doc_name} set {escape(variable_name)}"/>'
        )

    def _db_operation_xml(
        self,
        operation: str,
        sql_text: str,
        params: list[str],
        names: MuleNames,
        doc_name: str,
    ) -> list[str]:
        mule_sql, param_map = parameterize_sql(sql_text, params)
        param_expr = "{" + ", ".join(f"{key}: {value}" for key, value in param_map.items()) + "}"
        tag = {
            "select": "db:select",
            "insert": "db:insert",
            "update": "db:update",
            "stored-procedure": "db:stored-procedure",
        }.get(operation, "db:select")
        lines = [
            f'<{tag} config-ref="{names.db_config}" doc:name="{doc_name} {operation}">',
            f"  <db:sql><![CDATA[{mule_sql}]]></db:sql>",
        ]
        if param_map:
            lines.append(f'  <db:input-parameters><![CDATA[#[{param_expr}]]]></db:input-parameters>')
        lines.append(f"</{tag}>")
        return lines

    def _choice_raise_error_xml(self, statement: ESQLStatement, doc_name: str) -> list[str]:
        condition = self._dw._expression_to_dw(statement.condition or "true")
        lines = [f'<choice doc:name="{doc_name} route">']
        emitted = False
        for child in statement.children or []:
            if child.kind == "ELSE":
                continue
            if child.kind == "THROW":
                message = extract_throw_message(child.expression or child.text or "")
                lines.append(f'  <when expression="#[{condition}]">')
                lines.append(
                    f'    <raise-error type="MIGRATION:USER_EXCEPTION" description="{escape(message)}" doc:name="{doc_name} business error"/>'
                )
                lines.append("  </when>")
                emitted = True
            if child.kind in {"IF", "ELSEIF"}:
                child_condition = self._dw._expression_to_dw(child.condition or statement.condition or "true")
                throw_stmt = next((item for item in child.children if item.kind == "THROW"), None)
                if throw_stmt:
                    message = extract_throw_message(throw_stmt.expression or throw_stmt.text or "")
                    lines.append(f'  <when expression="#[{child_condition}]">')
                    lines.append(
                        f'    <raise-error type="MIGRATION:USER_EXCEPTION" description="{escape(message)}" doc:name="{doc_name} business error"/>'
                    )
                    lines.append("  </when>")
                    emitted = True
        if not emitted:
            message = extract_throw_message(statement.text or "")
            lines.append(f'  <when expression="#[{condition}]">')
            lines.append(
                f'    <raise-error type="MIGRATION:USER_EXCEPTION" description="{escape(message)}" doc:name="{doc_name} business error"/>'
            )
            lines.append("  </when>")
        lines.append("</choice>")
        return lines

    def _choice_routing_xml(self, statement: ESQLStatement, doc_name: str) -> list[str]:
        condition = self._dw._expression_to_dw(statement.condition or "true")
        lines = [
            f'<choice doc:name="{doc_name} route">',
            f'  <when expression="#[{condition}]">',
            f'    <logger level="INFO" message="Routing branch — manual review required" doc:name="{doc_name} route when"/>',
            "  </when>",
            "  <otherwise>",
            f'    <logger level="INFO" message="Routing otherwise — manual review required" doc:name="{doc_name} route otherwise"/>',
            "  </otherwise>",
            "</choice>",
        ]
        return lines


# Re-export helpers for backward compatibility with existing imports
__all__ = [
    "ComputeProcessorGenerator",
    "ComputeProcessorResult",
    "classify_sql",
    "environment_variable_name",
    "extract_throw_message",
    "is_environment_assignment",
    "is_error_routing_if",
    "is_output_mapping",
    "is_passthru_expression",
    "parameterize_sql",
    "parse_passthru",
    "select_result_expression",
    "ESQLResolver",
]
