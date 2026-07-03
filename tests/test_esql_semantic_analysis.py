"""Tests for ESQL semantic analysis and operation graph enrichment."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from migration.iib.generators.esql_resolver import link_compute_nodes
from migration.iib.ir.iib_ir_models import Flow, MigrationProject, Node, NodeKind
from migration.iib.parsers.esql_parser import ESQLParser
from migration.iib.semantic.semantic_analyzer import ESQLSemanticAnalyzer


def _analyze_body(esql: str, **kwargs: str):
    return ESQLSemanticAnalyzer().analyze_source(esql, **kwargs)


def _project(tmp_path: Path, esql: str, routine: str = "Main") -> tuple[MigrationProject, Node]:
    esql_path = tmp_path / "SemanticTest.esql"
    esql_path.write_text(
        f"""CREATE COMPUTE MODULE SemanticTestModule
CREATE PROCEDURE {routine}() BEGIN
{esql}
END;
END MODULE;
""",
        encoding="utf-8",
    )
    transformation = ESQLParser().parse(esql_path)
    node = Node(
        id="semantic-compute",
        name="SemanticTest",
        kind=NodeKind.COMPUTE,
        configuration={"computeExpression": f"esql:routine:SemanticTestModule.{routine}"},
    )
    project = MigrationProject(
        name="semantic-test",
        project_path=str(tmp_path),
        flows=[Flow(name="Flow", nodes=[node])],
        transformations=[transformation],
    )
    link_compute_nodes(project)
    return project, node


def test_symbol_table_declare_and_set() -> None:
    semantic = _analyze_body(
        """
  DECLARE counter INTEGER 0;
  SET counter = counter + 1;
  SET OutputRoot.JSON.Data.count = counter;
"""
    )
    names = {symbol.name for symbol in semantic.symbols}
    assert "counter" in names
    set_sem = semantic.for_index(1)
    assert set_sem is not None
    assert "counter" in set_sem.read_set
    output_sem = semantic.for_index(2)
    assert output_sem is not None
    assert "OutputRoot.JSON.Data.count" in output_sem.tree_writes


def test_nested_if_tree_reads() -> None:
    semantic = _analyze_body(
        """
  DECLARE status CHARACTER '';
  SET status = InputRoot.XMLNSC.Order.Status;
  IF status = 'NEW' THEN
    SET OutputRoot.XMLNSC.Response.Code = 'N';
  ELSEIF status = 'OLD' THEN
    SET OutputRoot.XMLNSC.Response.Code = 'O';
  ELSE
    SET OutputRoot.XMLNSC.Response.Code = 'U';
  END IF;
"""
    )
    reads = {ref for item in semantic.statements for ref in item.tree_reads}
    assert "InputRoot.XMLNSC.Order.Status" in reads
    writes = {ref for item in semantic.statements for ref in item.tree_writes}
    assert any(ref.startswith("OutputRoot.XMLNSC.Response") for ref in writes)


def test_environment_manipulation_side_effect() -> None:
    semantic = _analyze_body("SET Environment.Variables.traceId = 'abc';")
    item = semantic.for_index(0)
    assert item is not None
    assert "environment_write" in item.side_effects
    assert "Environment.Variables.traceId" in item.tree_writes


def test_database_passthru_side_effect() -> None:
    semantic = _analyze_body(
        """
  DECLARE customerId CHARACTER InputRoot.XMLNSC.Order.CustId;
  SET Environment.Variables.custStatus =
      PASSTHRU('SELECT STATUS FROM CUSTOMERS WHERE ID = ?', customerId);
"""
    )
    db_stmt = semantic.for_index(1)
    assert db_stmt is not None
    assert "database" in db_stmt.side_effects


def test_propagate_side_effect() -> None:
    semantic = _analyze_body("PROPAGATE TO TERMINAL 'out' DELETE NONE;")
    item = semantic.for_index(0)
    assert item is not None
    assert "propagate" in item.side_effects
    assert item.control_successors == []


def test_return_false_terminates_control_flow() -> None:
    semantic = _analyze_body(
        """
  SET OutputRoot.JSON.Data.ok = TRUE;
  RETURN FALSE;
  SET OutputRoot.JSON.Data.skipped = TRUE;
"""
    )
    return_stmt = semantic.for_index(1)
    skipped = semantic.for_index(2)
    assert return_stmt is not None
    assert skipped is not None
    assert return_stmt.control_successors == []
    assert skipped.is_dead_code


def test_shared_variable_symbol() -> None:
    semantic = _analyze_body("SET Shared.Variables.correlationId = 'xyz';")
    assert any("Shared" in symbol.name for symbol in semantic.symbols)


def test_data_flow_dependencies() -> None:
    semantic = _analyze_body(
        """
  DECLARE a INTEGER 1;
  DECLARE b INTEGER 2;
  SET b = a + 1;
  SET OutputRoot.JSON.Data.result = b;
"""
    )
    set_b = next(item for item in semantic.statements if item.statement_kind == "SET" and "b" in item.write_set)
    assert set_b is not None
    assert 0 in set_b.data_dependencies or 1 in set_b.data_dependencies


def test_operation_graph_enrichment_end_to_end(tmp_path: Path) -> None:
    esql = """
  DECLARE customerId CHARACTER InputRoot.XMLNSC.Order.CustId;
  SET Environment.Variables.custStatus =
      PASSTHRU('SELECT STATUS FROM CUSTOMERS WHERE ID = ?', customerId);
  SET OutputRoot.XMLNSC.Response.CustomerId = customerId;
  IF Environment.Variables.custStatus = 'BLOCKED' THEN
    THROW USER EXCEPTION VALUES ('Customer is blocked');
  END IF;
"""
    project, node = _project(tmp_path, esql)
    graph = node.compute_graph
    assert graph is not None
    assert graph.semantic_summary.get("statement_count", 0) > 0
    enriched = [op for op in graph.operations if op.read_set or op.write_set or op.side_effects]
    assert enriched
    db_ops = [op for op in graph.operations if "database" in op.side_effects]
    assert db_ops
    assert db_ops[0].source_ast_refs


def test_complex_compute_module_enrichment(tmp_path: Path) -> None:
    esql = """
  DECLARE i INTEGER 0;
  DECLARE total INTEGER 0;
  SET i = 1;
  WHILE i <= 10 DO
    SET total = total + i;
    SET i = i + 1;
  END WHILE;
  SET OutputRoot.JSON.Data.total = total;
  CALL CopyMessageHeaders();
  PROPAGATE TO TERMINAL 'out' DELETE NONE;
"""
    project, node = _project(tmp_path, esql)
    graph = node.compute_graph
    assert graph is not None
    all_effects = [effect for op in graph.operations for effect in (op.side_effects or [])]
    assert "propagate" in all_effects or "output_tree_write" in all_effects


def test_attach_compute_graph_backward_compatible(tmp_path: Path) -> None:
    esql = "SET OutputRoot.JSON.Data.value = InputRoot.JSON.Data.value;"
    project, node = _project(tmp_path, esql)
    assert node.compute_operations
    assert all(hasattr(op, "read_set") for op in node.compute_operations)
    assert node.compute_graph is not None
    assert isinstance(node.compute_graph.semantic_summary, dict)


def test_unresolved_module_reference() -> None:
    semantic = _analyze_body("SET OutputRoot.JSON.Data.x = UnknownModule.GetValue();")
    assert "UnknownModule" in semantic.unresolved_references
