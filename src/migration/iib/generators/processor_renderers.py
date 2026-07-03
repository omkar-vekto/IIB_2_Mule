"""Render PlannedProcessor objects into Mule XML fragments (no IBM node knowledge)."""
from __future__ import annotations

from collections.abc import Callable
from xml.sax.saxutils import escape

from migration.iib.generators.compute_classifier import parameterize_sql
from migration.iib.generators.expression_utils import esql_to_dw_simple
from migration.iib.generators.mule_names import MuleNames
from migration.iib.knowledge.models.conversion_plan import PlannedProcessor

ProcessorRenderer = Callable[[PlannedProcessor, str, MuleNames], list[str]]


def _meta(processor: PlannedProcessor) -> dict:
    return processor.metadata or {}


def render_ibm_mq_listener(processor: PlannedProcessor, doc_name: str, names: MuleNames) -> list[str]:
    meta = _meta(processor)
    config_ref = processor.config_ref or names.ibm_mq_config
    destination = meta.get("destination", meta.get("queueName", "${ibmmq.queue.input}"))
    txn = meta.get("transactionalAction", meta.get("mule_transaction_action", "ALWAYS_BEGIN"))
    consumers = meta.get("numberOfConsumers", "4")
    return [
        f'<ibm-mq:listener config-ref="{config_ref}" destination="{destination}" '
        f'numberOfConsumers="{consumers}" transactionalAction="{txn}" doc:name="{doc_name}"/>'
    ]


def render_ibm_mq_publish(processor: PlannedProcessor, doc_name: str, names: MuleNames) -> list[str]:
    meta = _meta(processor)
    config_ref = processor.config_ref or names.ibm_mq_config
    destination = meta.get("destination", meta.get("queueName", "${ibmmq.queue.output}"))
    txn = meta.get("transactionalAction", meta.get("mule_transaction_action", "JOIN_IF_POSSIBLE"))
    return [
        f'<ibm-mq:publish config-ref="{config_ref}" destination="{destination}" '
        f'transactionalAction="{txn}" doc:name="{doc_name}"/>'
    ]


def render_http_listener(processor: PlannedProcessor, doc_name: str, names: MuleNames) -> list[str]:
    meta = _meta(processor)
    config_ref = processor.config_ref or names.http_listener_config
    path = meta.get("path", meta.get("httpPath", "/*"))
    methods = meta.get("allowedMethods", meta.get("httpMethodRestriction", "GET,POST,PUT,DELETE"))
    return [
        f'<http:listener config-ref="{config_ref}" path="{path}" '
        f'allowedMethods="{methods}" doc:name="{doc_name}"/>'
    ]


def render_http_request(processor: PlannedProcessor, doc_name: str, names: MuleNames) -> list[str]:
    meta = _meta(processor)
    config_ref = processor.config_ref or names.http_request_config
    method = meta.get("method", meta.get("httpMethod", "POST"))
    path = meta.get("path", "/")
    timeout = meta.get("responseTimeout", meta.get("timeout", "30000"))
    return [
        f'<http:request config-ref="{config_ref}" method="{method}" '
        f'path="{path}" responseTimeout="{timeout}" doc:name="{doc_name}"/>'
    ]


def render_db_operation(processor: PlannedProcessor, doc_name: str, names: MuleNames) -> list[str]:
    meta = _meta(processor)
    config_ref = processor.config_ref or names.db_config
    tag = processor.processor_type
    sql_text = meta.get("sql", "SELECT 1")
    sql_operation = meta.get("sql_operation", tag.rsplit(":", 1)[-1].replace("stored-procedure", "stored-procedure"))
    if tag == "db:select":
        sql_operation = "select"
    elif tag == "db:insert":
        sql_operation = "insert"
    elif tag == "db:update":
        sql_operation = "update"
    elif tag == "db:stored-procedure":
        sql_operation = "stored-procedure"
    params = meta.get("params", [])
    mule_sql, param_map = parameterize_sql(sql_text, params)
    param_expr = "{" + ", ".join(f"{key}: {value}" for key, value in param_map.items()) + "}"
    lines = [
        f'<{tag} config-ref="{config_ref}" doc:name="{doc_name} {sql_operation}">',
        f"  <db:sql><![CDATA[{mule_sql}]]></db:sql>",
    ]
    if param_map:
        lines.append(f'  <db:input-parameters><![CDATA[#[{param_expr}]]]></db:input-parameters>')
    lines.append(f"</{tag}>")
    return lines


def render_ee_transform(processor: PlannedProcessor, doc_name: str, names: MuleNames) -> list[str]:
    meta = _meta(processor)
    dwl_name = meta.get("dwl_name", f"{doc_name}.dwl")
    label = meta.get("map_label", "")
    transform_name = f"{doc_name} map {label}".strip() if label else doc_name
    return [
        f'<ee:transform doc:name="{escape(transform_name)}">',
        "  <ee:message>",
        f'    <ee:set-payload resource="classpath:dwl/{dwl_name}"/>',
        "  </ee:message>",
        "</ee:transform>",
    ]


def render_set_variable(processor: PlannedProcessor, doc_name: str, names: MuleNames) -> list[str]:
    meta = _meta(processor)
    var_name = meta.get("variable_name", "var")
    value = meta.get("value_expression", "payload")
    return [
        f'<set-variable variableName="{escape(var_name)}" '
        f'value="#[{value}]" doc:name="{doc_name} set {escape(var_name)}"/>'
    ]


def render_choice(processor: PlannedProcessor, doc_name: str, names: MuleNames) -> list[str]:
    meta = _meta(processor)
    condition = esql_to_dw_simple(meta.get("filterExpression", meta.get("condition", "payload != null")))
    return [
        f'<choice doc:name="{doc_name}">',
        f'  <when expression="#[{condition}]">',
        "  </when>",
        "  <otherwise>",
        '    <logger level="WARN" message="Filtered out" doc:name="Filtered"/>',
        "  </otherwise>",
        "</choice>",
    ]


def render_logger(processor: PlannedProcessor, doc_name: str, names: MuleNames) -> list[str]:
    meta = _meta(processor)
    level = str(meta.get("level", meta.get("traceLevel", "INFO"))).upper()
    message = meta.get("message", "IIB Trace node")
    return [f'<logger level="{level}" message="{escape(message)}: #[payload]" doc:name="{doc_name}"/>']


def render_raise_error(processor: PlannedProcessor, doc_name: str, names: MuleNames) -> list[str]:
    meta = _meta(processor)
    error_type = meta.get("errorType", meta.get("exceptionName", "APP:ERROR"))
    description = meta.get("description", meta.get("message", "Error from IIB Throw node"))
    return [f'<raise-error type="{error_type}" description="{escape(description)}" doc:name="{doc_name}"/>']


def render_file_listener(processor: PlannedProcessor, doc_name: str, names: MuleNames) -> list[str]:
    meta = _meta(processor)
    config_ref = processor.config_ref or names.file_config
    directory = meta.get("directory", meta.get("inputDirectory", "${file.workingDir}"))
    return [f'<file:listener config-ref="{config_ref}" directory="{directory}" doc:name="{doc_name}"/>']


def render_file_write(processor: PlannedProcessor, doc_name: str, names: MuleNames) -> list[str]:
    meta = _meta(processor)
    config_ref = processor.config_ref or names.file_config
    output_dir = meta.get("path", meta.get("outputDirectory", "${file.outputDir}"))
    return [
        f'<file:write config-ref="{config_ref}" '
        f'path="{output_dir}/#[vars.fileName default \'output.xml\']" doc:name="{doc_name}"/>'
    ]


def render_java_invoke_static(processor: PlannedProcessor, doc_name: str, names: MuleNames) -> list[str]:
    meta = _meta(processor)
    java_class = meta.get("javaClass", meta.get("java_reference", "com.example.MigrationTransform"))
    return [
        f'<!-- JavaCompute {doc_name}: manual review required -->',
        f'<!-- Original class: {escape(java_class)} -->',
        f'<java:invoke-static class="{escape(java_class)}" method="evaluate(MuleEventContext)" doc:name="{doc_name}">',
        f'  <!-- TODO: Refactor {escape(java_class)} to use MuleEventContext instead of MbMessageAssembly -->',
        "</java:invoke-static>",
    ]


PROCESSOR_RENDERERS: dict[str, ProcessorRenderer] = {
    "ibm-mq:listener": render_ibm_mq_listener,
    "ibm-mq:publish": render_ibm_mq_publish,
    "http:listener": render_http_listener,
    "http:request": render_http_request,
    "db:select": render_db_operation,
    "db:insert": render_db_operation,
    "db:update": render_db_operation,
    "db:stored-procedure": render_db_operation,
    "ee:transform": render_ee_transform,
    "set-variable": render_set_variable,
    "choice": render_choice,
    "logger": render_logger,
    "raise-error": render_raise_error,
    "file:listener": render_file_listener,
    "file:write": render_file_write,
    "java:invoke-static": render_java_invoke_static,
}


def render_planned_processor(
    processor: PlannedProcessor,
    doc_name: str,
    names: MuleNames,
) -> list[str]:
    renderer = PROCESSOR_RENDERERS.get(processor.processor_type)
    if renderer is None:
        return [f'<!-- unhandled processor type: {processor.processor_type} -->']
    return renderer(processor, doc_name, names)
