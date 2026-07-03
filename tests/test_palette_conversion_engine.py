"""Tests for PaletteConversionEngine."""
from __future__ import annotations

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from migration.iib.engines.migration_context import MigrationContext
from migration.iib.engines.palette_conversion_engine import PaletteConversionEngine
from migration.iib.generators.esql_resolver import link_compute_nodes
from migration.iib.generators.mule_xml_generator import MuleXMLGenerator
from migration.iib.ir.iib_ir_models import Flow, MigrationProject, Node, NodeKind
from migration.iib.knowledge.loader import KnowledgeLoader
from migration.iib.parsers.esql_parser import ESQLParser

MIXED_ESQL = """CREATE COMPUTE MODULE ProcessOrderModule
CREATE PROCEDURE ProcessOrder() BEGIN
  DECLARE customerId CHARACTER InputRoot.XMLNSC.Order.CustId;
  SET Environment.Variables.custStatus =
      PASSTHRU('SELECT STATUS FROM CUSTOMERS WHERE ID = ?', customerId);
  SET OutputRoot.XMLNSC.Response.CustomerId = customerId;
  IF Environment.Variables.custStatus = 'BLOCKED' THEN
    THROW USER EXCEPTION VALUES ('Customer is blocked');
  END IF;
END;
END MODULE;
"""


def _context(project: MigrationProject) -> MigrationContext:
    return MigrationContext(project=project, registry=KnowledgeLoader().registry)


def test_engine_does_not_support_unknown_nodes() -> None:
    engine = PaletteConversionEngine()
    node = Node(id="n1", name="Unknown", kind=NodeKind.KAFKA_CONSUMER)
    assert engine.supports(node) is False
    assert engine.convert(node, _context(MigrationProject(name="x", project_path="."))) is None


def test_mq_input_processor_and_config_planning() -> None:
    engine = PaletteConversionEngine()
    node = Node(
        id="mq1",
        name="OrderInput",
        kind=NodeKind.MQ_INPUT,
        configuration={"queueName": "ORDER.IN", "transactionMode": "automatic"},
    )
    project = MigrationProject(name="app", project_path=".", flows=[Flow(name="F", nodes=[node])])
    plan = engine.convert(node, _context(project))
    assert plan is not None
    assert len(plan.processors) == 1
    assert plan.processors[0].processor_type == "ibm-mq:listener"
    assert plan.processors[0].confidence >= 0.9
    assert plan.processors[0].metadata.get("destination") == "ORDER.IN"
    assert any(cfg.dedupe_key == "ibm-mq" for cfg in plan.global_configurations)
    assert any(dep.artifact_id == "mule-ibm-mq-connector" for dep in plan.dependencies)
    assert any(ns.prefix in {"ibm-mq", "ibm_mq"} or "ibm" in ns.namespace_url for ns in plan.namespaces)


def test_mq_output_publish_planning() -> None:
    engine = PaletteConversionEngine()
    node = Node(id="mqo", name="OrderOutput", kind=NodeKind.MQ_OUTPUT, configuration={"queueName": "ORDER.OUT"})
    plan = engine.convert(node, _context(MigrationProject(name="app", project_path=".")))
    assert plan is not None
    assert plan.processors[0].processor_type == "ibm-mq:publish"


def test_http_input_and_request_planning() -> None:
    engine = PaletteConversionEngine()
    listener = Node(
        id="h1",
        name="API",
        kind=NodeKind.HTTP_INPUT,
        configuration={"path": "/api/orders", "httpMethodRestriction": "POST"},
    )
    request = Node(
        id="h2",
        name="CallAPI",
        kind=NodeKind.HTTP_REQUEST,
        configuration={"httpMethod": "GET", "path": "/status", "timeout": "5000"},
    )
    for node, expected in ((listener, "http:listener"), (request, "http:request")):
        plan = engine.convert(node, _context(MigrationProject(name="app", project_path=".")))
        assert plan is not None
        assert plan.processors[0].processor_type == expected
    listener_plan = engine.convert(listener, _context(MigrationProject(name="app", project_path=".")))
    assert any(cfg.dedupe_key == "http" for cfg in listener_plan.global_configurations)


def test_database_operation_planning() -> None:
    engine = PaletteConversionEngine()
    select_node = Node(id="db1", name="Lookup", kind=NodeKind.DATABASE, configuration={"sql": "SELECT * FROM ORDERS"})
    insert_node = Node(id="db2", name="Insert", kind=NodeKind.DATABASE, configuration={"sql": "INSERT INTO ORDERS VALUES (?)"})
    select_plan = engine.convert(select_node, _context(MigrationProject(name="app", project_path=".")))
    insert_plan = engine.convert(insert_node, _context(MigrationProject(name="app", project_path=".")))
    assert select_plan is not None and select_plan.processors[0].processor_type == "db:select"
    assert insert_plan is not None and insert_plan.processors[0].processor_type == "db:insert"


def test_throw_trace_filter_planning() -> None:
    engine = PaletteConversionEngine()
    throw_node = Node(id="t1", name="Fail", kind=NodeKind.THROW, configuration={"exceptionName": "APP:ERR", "message": "bad"})
    trace_node = Node(id="tr1", name="Log", kind=NodeKind.TRACE, configuration={"traceLevel": "DEBUG", "message": "trace"})
    filter_node = Node(id="f1", name="Filter", kind=NodeKind.FILTER, configuration={"filterExpression": "payload.id != null"})
    assert engine.convert(throw_node, _context(MigrationProject(name="app", project_path="."))).processors[0].processor_type == "raise-error"
    assert engine.convert(trace_node, _context(MigrationProject(name="app", project_path="."))).processors[0].processor_type == "logger"
    assert engine.convert(filter_node, _context(MigrationProject(name="app", project_path="."))).processors[0].processor_type == "choice"


def test_file_nodes_planning() -> None:
    engine = PaletteConversionEngine()
    file_in = Node(id="fi", name="Read", kind=NodeKind.FILE_INPUT, configuration={"inputDirectory": "/in"})
    file_out = Node(id="fo", name="Write", kind=NodeKind.FILE_OUTPUT, configuration={"outputDirectory": "/out"})
    assert engine.convert(file_in, _context(MigrationProject(name="app", project_path="."))).processors[0].processor_type == "file:listener"
    assert engine.convert(file_out, _context(MigrationProject(name="app", project_path="."))).processors[0].processor_type == "file:write"


def test_java_compute_planning_includes_manual_action() -> None:
    engine = PaletteConversionEngine()
    node = Node(
        id="j1",
        name="JavaTransform",
        kind=NodeKind.JAVA_COMPUTE,
        configuration={"javaClass": "com.example.Transform"},
    )
    plan = engine.convert(node, _context(MigrationProject(name="app", project_path=".")))
    assert plan is not None
    assert plan.processors[0].processor_type == "java:invoke-static"
    assert any(action.action_id.endswith("java_refactor") for action in plan.manual_actions)


def test_compute_uses_existing_operation_graph(tmp_path: Path) -> None:
    esql_path = tmp_path / "ProcessOrder.esql"
    esql_path.write_text(MIXED_ESQL, encoding="utf-8")
    transformation = ESQLParser().parse(esql_path)
    node = Node(
        id="c1",
        name="ProcessOrder",
        kind=NodeKind.COMPUTE,
        configuration={"computeExpression": "esql:routine:ProcessOrderModule.ProcessOrder"},
    )
    project = MigrationProject(
        name="app",
        project_path=str(tmp_path),
        flows=[Flow(name="OrderFlow", nodes=[node])],
        transformations=[transformation],
    )
    link_compute_nodes(project)
    plan = PaletteConversionEngine().convert(node, _context(project))
    assert plan is not None
    assert len(plan.processors) >= 4
    processor_types = {p.processor_type for p in plan.processors}
    assert "db:select" in processor_types
    assert "set-variable" in processor_types
    assert "ee:transform" in processor_types
    assert all(p.source_operation_ids for p in plan.processors if p.processor_type != "ee:transform" or p.metadata.get("fallback") is None)
    assert plan.confidence > 0


def test_dependency_and_namespace_deduplication() -> None:
    engine = PaletteConversionEngine()
    node = Node(id="mq1", name="In", kind=NodeKind.MQ_INPUT, configuration={"queueName": "Q"})
    plan = engine.convert(node, _context(MigrationProject(name="app", project_path=".")))
    assert plan is not None
    dep_ids = [dep.artifact_id for dep in plan.dependencies]
    assert len(dep_ids) == len(set(dep_ids))
    ns_prefixes = [ns.prefix for ns in plan.namespaces]
    assert len(ns_prefixes) == len(set(ns_prefixes))


def test_mule_xml_generator_backward_compatible_without_flag() -> None:
    gen = MuleXMLGenerator(use_conversion_plans=False)
    assert gen.use_conversion_plans is False
    project = MigrationProject(
        name="app",
        project_path=".",
        flows=[Flow(name="F", nodes=[Node(name="MQ", kind=NodeKind.MQ_INPUT)])],
    )
    artifacts = gen.generate_artifacts(project)
    assert artifacts
    assert gen.conversion_plans == {}


def test_mule_xml_generator_attaches_plans_when_flag_enabled() -> None:
    gen = MuleXMLGenerator(use_conversion_plans=True)
    node = Node(id="mq1", name="MQ", kind=NodeKind.MQ_INPUT, configuration={"queueName": "Q"})
    project = MigrationProject(name="app", project_path=".", flows=[Flow(name="F", nodes=[node])])
    artifacts = gen.generate_artifacts(project)
    assert artifacts
    assert "mq1" in gen.conversion_plans
    assert node.conversion_plan is not None
    assert node.conversion_plan.processors[0].processor_type == "ibm-mq:listener"
    flow_xml = next(iter(artifacts.values()))
    assert "ibm-mq:listener" in flow_xml
