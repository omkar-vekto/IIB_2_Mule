"""Tests for ConversionPlanRenderer and hybrid MuleXMLGenerator execution."""
from __future__ import annotations

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from migration.iib.engines.migration_context import MigrationContext
from migration.iib.engines.palette_conversion_engine import PaletteConversionEngine
from migration.iib.generators.conversion_plan_renderer import ConversionPlanRenderer
from migration.iib.generators.esql_resolver import link_compute_nodes
from migration.iib.generators.mule_names import MuleNames
from migration.iib.generators.mule_xml_generator import MuleXMLGenerator
from migration.iib.generators.processor_renderers import PROCESSOR_RENDERERS
from migration.iib.ir.iib_ir_models import Flow, MigrationProject, Node, NodeKind
from migration.iib.knowledge.loader import KnowledgeLoader
from migration.iib.parsers.esql_parser import ESQLParser

MIXED_ESQL = """CREATE COMPUTE MODULE ProcessOrderModule
CREATE PROCEDURE ProcessOrder() BEGIN
  DECLARE customerId CHARACTER InputRoot.XMLNSC.Order.CustId;
  SET Environment.Variables.custStatus =
      PASSTHRU('SELECT STATUS FROM CUSTOMERS WHERE ID = ?', customerId);
  SET OutputRoot.XMLNSC.Response.CustomerId = customerId;
END;
END MODULE;
"""


def _plan_for(node: Node, project: MigrationProject):
    engine = PaletteConversionEngine(KnowledgeLoader().registry)
    return engine.convert(node, _context(project))


def _context(project: MigrationProject) -> MigrationContext:
    return MigrationContext(project=project, registry=KnowledgeLoader().registry)


def test_processor_renderer_registry_covers_palette_types() -> None:
    expected = {
        "ibm-mq:listener",
        "ibm-mq:publish",
        "http:listener",
        "http:request",
        "db:select",
        "db:insert",
        "db:update",
        "db:stored-procedure",
        "ee:transform",
        "set-variable",
        "choice",
        "logger",
        "raise-error",
        "file:listener",
        "file:write",
        "java:invoke-static",
    }
    assert expected.issubset(set(PROCESSOR_RENDERERS))


def test_conversion_plan_renderer_mq_input() -> None:
    node = Node(id="mq1", name="In", kind=NodeKind.MQ_INPUT, configuration={"queueName": "ORDER.IN"})
    project = MigrationProject(name="app", project_path=".", flows=[Flow(name="F", nodes=[node])])
    plan = _plan_for(node, project)
    assert plan is not None
    renderer = ConversionPlanRenderer()
    result = renderer.render(plan, names=MuleNames(project), doc_name="In", safe_name="In")
    xml = "\n".join(result.xml_lines)
    assert "ibm-mq:listener" in xml
    assert "ORDER.IN" in xml
    assert "ibmMqConfig" in xml
    assert not result.validation_issues
    assert "xmlns:ibm-mq" in result.namespaces or any("ibm" in k for k in result.namespaces)


def test_conversion_plan_renderer_database_insert() -> None:
    node = Node(
        id="db1",
        name="Insert",
        kind=NodeKind.DATABASE,
        configuration={"sql": "INSERT INTO ORDERS VALUES (?)"},
    )
    project = MigrationProject(name="app", project_path=".", flows=[Flow(name="F", nodes=[node])])
    plan = _plan_for(node, project)
    assert plan is not None
    result = ConversionPlanRenderer().render(plan, names=MuleNames(project), doc_name="Insert", safe_name="Insert")
    assert "db:insert" in "\n".join(result.xml_lines)


def test_conversion_plan_renderer_compute_from_operation_graph(tmp_path: Path) -> None:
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
        flows=[Flow(name="F", nodes=[node])],
        transformations=[transformation],
    )
    link_compute_nodes(project)
    plan = _plan_for(node, project)
    assert plan is not None
    result = ConversionPlanRenderer().render(
        plan,
        names=MuleNames(project),
        doc_name="ProcessOrder",
        safe_name="ProcessOrder",
    )
    xml = "\n".join(result.xml_lines)
    assert "db:select" in xml
    assert "set-variable" in xml
    assert result.dwl_files
    assert len(result.rendered_processors) == len(plan.processors)


def test_hybrid_generator_uses_plan_renderer_when_enabled() -> None:
    node = Node(id="mq1", name="MQ", kind=NodeKind.MQ_INPUT, configuration={"queueName": "Q1"})
    project = MigrationProject(name="app", project_path=".", flows=[Flow(name="F", nodes=[node])])
    legacy = MuleXMLGenerator(use_conversion_plans=False)
    hybrid = MuleXMLGenerator(use_conversion_plans=True)
    legacy_xml = next(iter(legacy.generate_artifacts(project).values()))
    hybrid_xml = next(iter(hybrid.generate_artifacts(project).values()))
    assert "ibm-mq:listener" in legacy_xml
    assert "ibm-mq:listener" in hybrid_xml
    assert "Q1" in hybrid_xml
    assert node.conversion_plan is not None


def test_unsupported_node_falls_back_to_legacy_with_flag_enabled() -> None:
    node = Node(id="k1", name="Kafka", kind=NodeKind.KAFKA_CONSUMER)
    project = MigrationProject(name="app", project_path=".", flows=[Flow(name="F", nodes=[node])])
    gen = MuleXMLGenerator(use_conversion_plans=True)
    xml = next(iter(gen.generate_artifacts(project).values()))
    assert node.conversion_plan is None
    assert "logger" in xml or "Kafka" in xml


def test_global_config_stubs_from_plans() -> None:
    node = Node(id="mq1", name="In", kind=NodeKind.MQ_INPUT, configuration={"queueName": "Q"})
    project = MigrationProject(name="app", project_path=".", flows=[Flow(name="F", nodes=[node])])
    plan = _plan_for(node, project)
    assert plan is not None
    lines = ConversionPlanRenderer().render_global_configurations([plan])
    assert lines
    assert "planned global config" in lines[0]
