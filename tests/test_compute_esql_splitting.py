"""Tests for ESQL routine splitting into multiple Mule processors."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from migration.iib.generators.compute_classifier import ComputeDecisionEngine
from migration.iib.generators.compute_processor_generator import ComputeProcessorGenerator
from migration.iib.generators.esql_resolver import ESQLResolver, link_compute_nodes, parse_compute_expression
from migration.iib.generators.mule_xml_generator import MuleXMLGenerator
from migration.iib.ir.iib_ir_builder import IIBIRBuilder
from migration.iib.ir.iib_ir_models import Flow, MigrationProject, Node, NodeKind, ProcessorType
from migration.iib.parsers.esql_parser import ESQLParser


def _compute_project(tmp_path: Path, esql: str, name: str, routine: str = "Main") -> tuple[MigrationProject, Node]:
    esql_path = tmp_path / f"{name}.esql"
    esql_path.write_text(esql, encoding="utf-8")
    transformation = ESQLParser().parse(esql_path)
    node = Node(
        id=f"{name}-compute",
        name=name,
        kind=NodeKind.COMPUTE,
        configuration={"computeExpression": f"esql:routine:{name}.{routine}"},
    )
    project = MigrationProject(
        name="test-app",
        project_path=str(tmp_path),
        flows=[Flow(name="TestFlow", nodes=[node])],
        transformations=[transformation],
    )
    link_compute_nodes(project)
    return project, node


MIXED_ESQL = """CREATE COMPUTE MODULE ProcessOrderModule
CREATE PROCEDURE ProcessOrder() BEGIN
  DECLARE customerId CHARACTER InputRoot.XMLNSC.Order.CustId;

  SET Environment.Variables.custStatus =
      PASSTHRU('SELECT STATUS FROM CUSTOMERS WHERE ID = ?', customerId);

  SET OutputRoot.XMLNSC.Response.CustomerId = customerId;
  SET OutputRoot.XMLNSC.Response.Status =
      TRIM(Environment.Variables.custStatus);

  IF Environment.Variables.custStatus = 'BLOCKED' THEN
    THROW USER EXCEPTION VALUES ('Customer is blocked');
  END IF;
END;
END MODULE;
"""


def test_parse_compute_expression_variants() -> None:
    module, routine = parse_compute_expression("esql:routine:ProcessOrderModule.ProcessOrder")
    assert module == "ProcessOrderModule"
    assert routine == "ProcessOrder"

    module, routine = parse_compute_expression("esql://routine/#ProcessOrderModule.Main")
    assert module == "ProcessOrderModule"
    assert routine == "Main"


def test_mixed_esql_splits_into_multiple_mule_processors(tmp_path: Path) -> None:
    esql_path = tmp_path / "ProcessOrder.esql"
    esql_path.write_text(MIXED_ESQL, encoding="utf-8")
    transformation = ESQLParser().parse(esql_path)

    node = Node(
        id="compute1",
        name="ProcessOrder",
        kind=NodeKind.COMPUTE,
        configuration={"computeExpression": "esql:routine:ProcessOrderModule.ProcessOrder"},
    )
    project = MigrationProject(
        name="order-app",
        project_path=str(tmp_path),
        flows=[Flow(name="OrderFlow", nodes=[node])],
        transformations=[transformation],
    )
    link_compute_nodes(project)

    result = ComputeProcessorGenerator().generate(node, project)
    xml = "\n".join(result.xml_lines)

    assert "set-variable" in xml
    assert "customerId" in xml
    assert "db:select" in xml
    assert "SELECT STATUS FROM CUSTOMERS" in xml
    assert "ee:transform" in xml
    assert "choice" in xml
    assert "raise-error" in xml
    assert "Customer is blocked" in xml
    assert "PASSTHRU" not in xml
    assert "ProcessOrder.dwl" in result.dwl_files
    assert "vars.customerId" in result.dwl_files["ProcessOrder.dwl"] or "customerId" in result.dwl_files["ProcessOrder.dwl"]
    assert "trim(vars.custStatus)" in result.dwl_files["ProcessOrder.dwl"]


def test_mule_xml_generator_emits_compute_dwl_artifacts(tmp_path: Path) -> None:
    esql_path = tmp_path / "ProcessOrder.esql"
    esql_path.write_text(MIXED_ESQL, encoding="utf-8")
    transformation = ESQLParser().parse(esql_path)
    node = Node(
        id="compute1",
        name="ProcessOrder",
        kind=NodeKind.COMPUTE,
        configuration={"computeExpression": "esql:routine:ProcessOrderModule.ProcessOrder"},
    )
    project = MigrationProject(
        name="order-app",
        project_path=str(tmp_path),
        flows=[Flow(name="OrderFlow", nodes=[node])],
        transformations=[transformation],
    )

    gen = MuleXMLGenerator()
    artifacts = gen.generate_artifacts(project)
    flow_xml = artifacts["src/main/mule/flows/OrderFlow.xml"]

    assert "db:select" in flow_xml
    assert "classpath:dwl/ProcessOrder.dwl" in flow_xml
    assert "ProcessOrder.dwl" in gen.dwl_artifacts


def test_ir_builder_links_compute_to_esql(tmp_path: Path) -> None:
    esql_path = tmp_path / "BuildOrder.esql"
    esql_path.write_text(
        """CREATE COMPUTE MODULE BuildOrder
CREATE FUNCTION Main() RETURNS BOOLEAN
BEGIN
  SET OutputRoot.JSON.Data.orderId = InputRoot.JSON.Data.id;
  RETURN TRUE;
END;
END MODULE;
""",
        encoding="utf-8",
    )
    msgflow = tmp_path / "Order.msgflow"
    msgflow.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<ecore:EPackage xmlns:ecore="http://www.eclipse.org/emf/2002/Ecore" xmlns:xmi="http://www.omg.org/XMI" name="OrderFlow">
  <nodes xmi:type="ComIbmComputeNode" xmi:id="compute1" name="BuildOrder" computeExpression="esql:routine:BuildOrder.Main"/>
</ecore:EPackage>
""",
        encoding="utf-8",
    )

    project = IIBIRBuilder().build(tmp_path)
    compute = project.flows[0].nodes[0]

    assert compute.configuration.get("esqlModule") == "BuildOrder"
    assert compute.configuration.get("esqlStatementCount", 0) >= 1

    resolved = ESQLResolver(project).resolve_compute(compute)
    assert resolved is not None
    assert any(stmt.kind == "SET" for stmt in resolved.statements)
    assert compute.compute_graph is not None
    assert compute.compute_graph.operations
    assert compute.configuration.get("computeOperationCount", 0) >= 1


PURE_MAPPING_ESQL = """CREATE COMPUTE MODULE MapOrder
CREATE FUNCTION Main() RETURNS BOOLEAN
BEGIN
  SET OutputRoot.JSON.Data.orderId = InputRoot.JSON.Data.id;
  SET OutputRoot.JSON.Data.status = 'NEW';
  RETURN TRUE;
END;
END MODULE;
"""

ROUTING_ESQL = """CREATE COMPUTE MODULE RouteOrder
CREATE FUNCTION Main() RETURNS BOOLEAN
BEGIN
  IF InputRoot.JSON.Data.priority = 'HIGH' THEN
    SET OutputRoot.JSON.Data.queue = 'EXPRESS';
  ELSE
    SET OutputRoot.JSON.Data.queue = 'STANDARD';
  END IF;
  RETURN TRUE;
END;
END MODULE;
"""

DB_ESQL = """CREATE COMPUTE MODULE DbLookup
CREATE PROCEDURE Main() BEGIN
  SET Environment.Variables.rowCount =
      PASSTHRU('SELECT COUNT(*) AS CNT FROM ORDERS WHERE ID = ?', InputRoot.JSON.Data.id);
END;
END MODULE;
"""

JAVA_ESQL = """CREATE COMPUTE MODULE JavaCall
CREATE FUNCTION Main() RETURNS BOOLEAN
BEGIN
  SET OutputRoot.JSON.Data.result = com.example.Transformer.transform(InputRoot.JSON.Data);
  RETURN TRUE;
END;
END MODULE;
"""

THROW_ESQL = """CREATE COMPUTE MODULE ThrowError
CREATE FUNCTION Main() RETURNS BOOLEAN
BEGIN
  IF InputRoot.JSON.Data.amount < 0 THEN
    THROW USER EXCEPTION VALUES ('Invalid amount');
  END IF;
  RETURN TRUE;
END;
END MODULE;
"""

VARIABLES_ESQL = """CREATE COMPUTE MODULE VarsOnly
CREATE FUNCTION Main() RETURNS BOOLEAN
BEGIN
  DECLARE orderId CHARACTER InputRoot.JSON.Data.id;
  SET Environment.Variables.orderId = orderId;
  RETURN TRUE;
END;
END MODULE;
"""

LARGE_ESQL = """CREATE COMPUTE MODULE LargeCompute
CREATE PROCEDURE Main() BEGIN
  DECLARE id CHARACTER InputRoot.JSON.Data.id;
  DECLARE status CHARACTER 'PENDING';
  SET Environment.Variables.id = id;
  SET Environment.Variables.dbStatus =
      PASSTHRU('SELECT STATUS FROM ORDERS WHERE ID = ?', id);
  SET OutputRoot.JSON.Data.id = id;
  SET OutputRoot.JSON.Data.status = TRIM(Environment.Variables.dbStatus);
  SET OutputRoot.JSON.Data.label = status;
  IF Environment.Variables.dbStatus = 'CANCELLED' THEN
    THROW USER EXCEPTION VALUES ('Order cancelled');
  END IF;
  TRACE BEFORE NODE;
END;
END MODULE;
"""


def test_pure_mapping_operation_graph(tmp_path: Path) -> None:
    project, node = _compute_project(tmp_path, PURE_MAPPING_ESQL, "MapOrder")
    graph = node.compute_graph
    assert graph is not None
    assert graph.mixed_logic is False
    assert graph.classifications == ["mapping"]
    assert len(graph.operations) == 1
    assert graph.operations[0].processor_type == ProcessorType.TRANSFORM.value
    assert graph.operations[0].confidence >= 0.9

    xml = "\n".join(ComputeProcessorGenerator().generate(node, project).xml_lines)
    assert "ee:transform" in xml
    assert "set-variable" not in xml


def test_routing_operation_graph(tmp_path: Path) -> None:
    project, node = _compute_project(tmp_path, ROUTING_ESQL, "RouteOrder")
    graph = node.compute_graph
    assert graph is not None
    assert "routing" in graph.classifications or "mapping" in graph.classifications
    processors = [op.processor_type for op in graph.operations]
    assert ProcessorType.TRANSFORM.value in processors or ProcessorType.CHOICE.value in processors


def test_database_operation_graph(tmp_path: Path) -> None:
    project, node = _compute_project(tmp_path, DB_ESQL, "DbLookup", routine="Main")
    graph = node.compute_graph
    assert graph is not None
    assert "database" in graph.classifications
    assert "variables" in graph.classifications
    db_ops = [op for op in graph.operations if op.processor_type == ProcessorType.DB_SELECT.value]
    assert db_ops
    assert db_ops[0].confidence >= 0.9
    assert db_ops[0].evidence.startswith("statement[")

    xml = "\n".join(ComputeProcessorGenerator().generate(node, project).xml_lines)
    assert "db:select" in xml


def test_java_operation_graph(tmp_path: Path) -> None:
    project, node = _compute_project(tmp_path, JAVA_ESQL, "JavaCall")
    graph = node.compute_graph
    assert graph is not None
    assert "java" in graph.classifications
    java_ops = [op for op in graph.operations if op.processor_type == ProcessorType.JAVA_INVOKE.value]
    assert java_ops
    assert "com.example" in java_ops[0].evidence or "com.example" in (java_ops[0].expression or "")


def test_throw_operation_graph(tmp_path: Path) -> None:
    project, node = _compute_project(tmp_path, THROW_ESQL, "ThrowError")
    graph = node.compute_graph
    assert graph is not None
    assert "exception" in graph.classifications
    choice_ops = [op for op in graph.operations if op.processor_type == ProcessorType.CHOICE.value]
    assert choice_ops
    assert choice_ops[0].metadata.get("error_routing") is True

    xml = "\n".join(ComputeProcessorGenerator().generate(node, project).xml_lines)
    assert "choice" in xml
    assert "raise-error" in xml
    assert "Invalid amount" in xml


def test_variables_operation_graph(tmp_path: Path) -> None:
    project, node = _compute_project(tmp_path, VARIABLES_ESQL, "VarsOnly")
    graph = node.compute_graph
    assert graph is not None
    assert "variables" in graph.classifications
    var_ops = [op for op in graph.operations if op.processor_type == ProcessorType.SET_VARIABLE.value]
    assert len(var_ops) >= 2
    assert var_ops[0].dependencies == []
    assert var_ops[1].dependencies == [var_ops[0].operation_id]

    xml = "\n".join(ComputeProcessorGenerator().generate(node, project).xml_lines)
    assert xml.count("set-variable") >= 2


def test_mixed_logic_operation_graph(tmp_path: Path) -> None:
    project, node = _compute_project(tmp_path, MIXED_ESQL, "ProcessOrder", routine="ProcessOrder")
    graph = node.compute_graph
    assert graph is not None
    assert graph.mixed_logic is True
    assert len(graph.classifications) >= 3
    assert node.configuration.get("computeMixedLogic") is True
    orders = [op.order for op in graph.operations]
    assert orders == sorted(orders)
    assert all(op.operation_id for op in graph.operations)


def test_large_compute_ordered_operation_graph(tmp_path: Path) -> None:
    project, node = _compute_project(tmp_path, LARGE_ESQL, "LargeCompute", routine="Main")
    graph = node.compute_graph
    assert graph is not None
    assert graph.mixed_logic is True
    assert len(graph.operations) >= 6
    processor_types = {op.processor_type for op in graph.operations}
    assert ProcessorType.SET_VARIABLE.value in processor_types
    assert ProcessorType.DB_SELECT.value in processor_types
    assert ProcessorType.TRANSFORM.value in processor_types
    assert ProcessorType.CHOICE.value in processor_types
    assert ProcessorType.LOGGER.value in processor_types

    for index, op in enumerate(graph.operations):
        if index == 0:
            assert op.dependencies == []
        else:
            assert op.dependencies == [graph.operations[index - 1].operation_id]


def test_classifier_without_link_uses_engine(tmp_path: Path) -> None:
    esql_path = tmp_path / "MapOrder.esql"
    esql_path.write_text(PURE_MAPPING_ESQL, encoding="utf-8")
    transformation = ESQLParser().parse(esql_path)
    node = Node(
        id="c1",
        name="MapOrder",
        kind=NodeKind.COMPUTE,
        configuration={"computeExpression": "esql:routine:MapOrder.Main"},
    )
    project = MigrationProject(
        name="test-app",
        project_path=str(tmp_path),
        flows=[Flow(name="TestFlow", nodes=[node])],
        transformations=[transformation],
    )
    graph = ComputeDecisionEngine().classify(node, project)
    assert len(graph.operations) == 1
    assert graph.operations[0].processor_type == ProcessorType.TRANSFORM.value
