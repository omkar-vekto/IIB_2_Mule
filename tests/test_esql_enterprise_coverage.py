"""Enterprise ESQL coverage tests — parser, semantic, classifier, DataWeave, validation."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from migration.iib.generators.compute_classifier import (
    ComputeDecisionEngine,
    attach_compute_graph,
    is_esql_procedure_call,
)
from migration.iib.generators.dataweave_generator import DataWeaveGenerator
from migration.iib.generators.esql_resolver import link_compute_nodes
from migration.iib.ir.iib_ir_models import Flow, MigrationProject, Node, NodeKind
from migration.iib.parsers.esql_parser import ESQLASTParser, ESQLParser
from migration.iib.semantic.esql_coverage import coverage_summary, is_supported
from migration.iib.semantic.esql_validator import validate_statements
from migration.iib.semantic.semantic_analyzer import ESQLSemanticAnalyzer, effective_kind


def _parse_body(esql: str):
    return ESQLASTParser(esql).parse()


def _project(tmp_path: Path, esql: str, routine: str = "Main") -> tuple[MigrationProject, Node]:
    esql_path = tmp_path / "Enterprise.esql"
    esql_path.write_text(
        f"""CREATE COMPUTE MODULE EnterpriseModule
CREATE PROCEDURE {routine}() BEGIN
{esql}
END;
END MODULE;
""",
        encoding="utf-8",
    )
    transformation = ESQLParser().parse(esql_path)
    node = Node(
        id="enterprise-compute",
        name="EnterpriseCompute",
        kind=NodeKind.COMPUTE,
        configuration={"computeExpression": f"esql:routine:EnterpriseModule.{routine}"},
    )
    project = MigrationProject(
        name="enterprise-test",
        project_path=str(tmp_path),
        flows=[Flow(name="Flow", nodes=[node])],
        transformations=[transformation],
    )
    link_compute_nodes(project)
    return project, node


# ---------------------------------------------------------------------------
# Parser — statement kind recognition
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "esql,expected_kind",
    [
        ("SET OutputRoot.JSON.Data.id = InputRoot.JSON.Data.orderId;", "SET"),
        ("DECLARE refVar REFERENCE TO InputRoot.JSON.Data;", "DECLARE"),
        ("DECLARE counter INTEGER 0;", "DECLARE"),
        ("MOVE InputRoot.JSON.Data TO OutputRoot.JSON.Data;", "MOVE"),
        ("CREATE FIELD OutputRoot.JSON.Data.newField;", "CREATE_FIELD"),
        ("CREATE LASTCHILD OF OutputRoot.XMLNSC.Body TYPE Name NAME 'item';", "CREATE_LASTCHILD"),
        ("CREATE FIRSTCHILD OF OutputRoot.XMLNSC.Body TYPE Name;", "CREATE_FIRSTCHILD"),
        ("CREATE NEXTSIBLING OF OutputRoot.XMLNSC.Item TYPE Item;", "CREATE_NEXTSIBLING"),
        ("CREATE PREVIOUSSIBLING OF OutputRoot.XMLNSC.Item TYPE Item;", "CREATE_PREVIOUSSIBLING"),
        ("CREATE FIELD OutputRoot.XMLNSC.Body PARSE InputRoot.BLOB.BLOB XMLNSC;", "CREATE_PARSE"),
        ("DELETE FIELD OutputRoot.JSON.Data.temp;", "DELETE_FIELD"),
        ("PROPAGATE TO TERMINAL 'out' ENVIRONMENT PATH;", "PROPAGATE"),
        ("RETURN TRUE;", "RETURN"),
        ("RETURN FALSE;", "RETURN"),
        ("CALL Helpers.Enrich();", "CALL"),
        ("PASSTHRU('SELECT * FROM ORDERS WHERE ID = ?', orderId);", "PASSTHRU"),
        ("SIGNAL EXCEPTION SET;", "SIGNAL"),
        ("RESIGNAL EXCEPTION;", "RESIGNAL"),
        ("THROW USER EXCEPTION MESSAGE 1234 VALUES('error');", "THROW"),
        ("WHILE counter < 10 DO SET counter = counter + 1; END WHILE;", "WHILE"),
        ("REPEAT SET counter = counter + 1; UNTIL counter >= 10; END REPEAT;", "REPEAT"),
        ("LOOP item AS InputRoot.JSON.Data.Items[] DO SET OutputRoot.JSON.Data.total = item.amount; END LOOP;", "LOOP"),
        ("FOR item AS InputRoot.JSON.Data.Items[] DO SET OutputRoot.JSON.Data.total = item.amount; END FOR;", "FOR"),
        ("LEAVE;", "LEAVE"),
        ("ITERATE;", "ITERATE"),
        ("IF InputRoot.JSON.Data.flag = TRUE THEN SET OutputRoot.JSON.Data.ok = TRUE; END IF;", "IF"),
        ("CASE InputRoot.JSON.Data.type WHEN 'A' THEN SET OutputRoot.JSON.Data.code = 1; ELSE SET OutputRoot.JSON.Data.code = 0; END CASE;", "CASE"),
        ("DECLARE HANDLER FOR EXCEPTION BEGIN SET OutputRoot.JSON.Data.error = TRUE; END;", "DECLARE_HANDLER"),
    ],
)
def test_parser_statement_kinds(esql: str, expected_kind: str) -> None:
    statements = _parse_body(esql)
    assert statements, f"No statements parsed from: {esql}"
    assert statements[0].statement_type == expected_kind


# ---------------------------------------------------------------------------
# Semantic analysis — tree refs and side effects
# ---------------------------------------------------------------------------
def test_semantic_move_tree_refs() -> None:
    semantic = ESQLSemanticAnalyzer().analyze_source(
        "MOVE InputRoot.JSON.Data TO OutputRoot.JSON.Data;"
    )
    item = semantic.for_index(0)
    assert item is not None
    assert "InputRoot.JSON.Data" in item.tree_reads
    assert "OutputRoot.JSON.Data" in item.tree_writes
    assert "tree_move" in item.side_effects


def test_semantic_create_lastchild_side_effect() -> None:
    semantic = ESQLSemanticAnalyzer().analyze_source(
        "CREATE LASTCHILD OF OutputRoot.XMLNSC.Body TYPE Item NAME 'line';"
    )
    item = semantic.for_index(0)
    assert item is not None
    assert "output_tree_write" in item.side_effects


def test_semantic_propagate_terminal() -> None:
    semantic = ESQLSemanticAnalyzer().analyze_source("PROPAGATE TO TERMINAL 'reply' ENVIRONMENT PATH;")
    item = semantic.for_index(0)
    assert item is not None
    assert "propagate" in item.side_effects


def test_semantic_nested_if_case() -> None:
    semantic = ESQLSemanticAnalyzer().analyze_source(
        """
  SET OutputRoot.JSON.Data.code = 'X';
  IF InputRoot.JSON.Data.type = 'A' THEN
    CASE InputRoot.JSON.Data.sub
      WHEN '1' THEN SET OutputRoot.JSON.Data.code = 'A1';
      ELSE SET OutputRoot.JSON.Data.code = 'AX';
    END CASE;
  END IF;
"""
    )
    assert len(semantic.statements) >= 2


# ---------------------------------------------------------------------------
# Classifier — deterministic operation mapping
# ---------------------------------------------------------------------------
def test_classifier_propagate_flow_ref(tmp_path: Path) -> None:
    _, node = _project(tmp_path, "PROPAGATE TO TERMINAL 'out' ENVIRONMENT PATH;")
    graph = attach_compute_graph(node, _)
    assert any(op.statement_kind == "PROPAGATE" and op.processor_type == "flow-ref" for op in graph.operations)


def test_classifier_move_in_mapping_batch(tmp_path: Path) -> None:
    _, node = _project(
        tmp_path,
        """
  MOVE InputRoot.JSON.Data TO OutputRoot.JSON.Data;
  SET OutputRoot.JSON.Data.status = 'OK';
""",
    )
    graph = attach_compute_graph(node, _)
    mapping_ops = [op for op in graph.operations if op.statement_kind == "MAPPING_BATCH"]
    assert mapping_ops
    assert "mapping" in mapping_ops[0].classifications


def test_classifier_procedure_call(tmp_path: Path) -> None:
    _, node = _project(tmp_path, "CALL SharedHelpers.Normalize();")
    graph = attach_compute_graph(node, _)
    call_ops = [op for op in graph.operations if op.statement_kind == "CALL"]
    assert call_ops
    assert call_ops[0].processor_type == "flow-ref-subflow"
    assert call_ops[0].metadata.get("procedure_call") is True


def test_classifier_return_true_skipped_as_boilerplate(tmp_path: Path) -> None:
    _, node = _project(
        tmp_path,
        """
  SET OutputRoot.JSON.Data.ok = TRUE;
  RETURN TRUE;
""",
    )
    graph = attach_compute_graph(node, _)
    return_ops = [op for op in graph.operations if op.statement_kind == "RETURN"]
    assert not return_ops
    assert any(op.statement_kind == "MAPPING_BATCH" for op in graph.operations)


def test_classifier_return_false(tmp_path: Path) -> None:
    _, node = _project(tmp_path, "RETURN FALSE;")
    graph = attach_compute_graph(node, _)
    return_ops = [op for op in graph.operations if op.statement_kind == "RETURN"]
    assert return_ops
    assert return_ops[0].metadata.get("continue_flow") is False


def test_classifier_signal_raise_error(tmp_path: Path) -> None:
    _, node = _project(tmp_path, "SIGNAL EXCEPTION SET;")
    graph = attach_compute_graph(node, _)
    assert any(op.processor_type == "raise-error" for op in graph.operations)


def test_is_esql_procedure_call() -> None:
    assert is_esql_procedure_call("CALL MyModule.MyProc();")
    assert not is_esql_procedure_call("CALL schema.stored_proc(?, ?);")
    assert not is_esql_procedure_call("PASSTHRU('SELECT 1');")


# ---------------------------------------------------------------------------
# DataWeave generation
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "esql,expected_fragment",
    [
        ("SET OutputRoot.JSON.Data.name = UPPER(InputRoot.JSON.Data.name);", "upper("),
        ("SET OutputRoot.JSON.Data.ts = CURRENT_TIMESTAMP;", "now()"),
        ("SET OutputRoot.JSON.Data.val = COALESCE(InputRoot.JSON.Data.x, 'default');", " default "),
        ("SET OutputRoot.JSON.Data.n = CAST(InputRoot.JSON.Data.s AS INTEGER);", "as Number"),
        ("SET OutputRoot.JSON.Data.pos = POSITION('x' IN InputRoot.JSON.Data.text);", "indexOf("),
        ("SET OutputRoot.JSON.Data.len = CARDINALITY(InputRoot.JSON.Data.items[]);", "sizeOf("),
        ("SET OutputRoot.JSON.Data.found = EXISTS(InputRoot.JSON.Data.optional);", "!= null"),
        ("SET OutputRoot.JSON.Data.trimmed = TRIM(InputRoot.JSON.Data.text);", "trim("),
        ("SET OutputRoot.JSON.Data.sub = SUBSTRING(InputRoot.JSON.Data.text FROM 1 FOR 3);", "[0 to"),
    ],
)
def test_dataweave_expression_functions(esql: str, expected_fragment: str) -> None:
    dw = DataWeaveGenerator()
    stmt = _parse_body(esql)[0]
    field = dw._stmt_to_dw_field(stmt)
    assert field is not None
    assert expected_fragment in field


def test_dataweave_move_and_create_lastchild() -> None:
    dw = DataWeaveGenerator()
    move_field = dw._stmt_to_dw_field(_parse_body("MOVE InputRoot.JSON.Data TO OutputRoot.JSON.Data;")[0])
    assert move_field is not None
    create_field = dw._stmt_to_dw_field(
        _parse_body("CREATE LASTCHILD OF OutputRoot.JSON.Data.items TYPE Item;")[0]
    )
    assert create_field is not None
    assert "Lastchild" in create_field or "items" in create_field


def test_dataweave_create_parse_json() -> None:
    dw = DataWeaveGenerator()
    stmt = _parse_body("CREATE FIELD OutputRoot.JSON.Data PARSE InputRoot.BLOB.BLOB JSON;")[0]
    field = dw._stmt_to_dw_field(stmt)
    assert field is not None
    assert "read(" in field
    assert "application/json" in field


def test_dataweave_nested_if_output() -> None:
    dw = DataWeaveGenerator()
    stmts = _parse_body(
        "IF InputRoot.JSON.Data.flag = TRUE THEN SET OutputRoot.JSON.Data.ok = TRUE; ELSE SET OutputRoot.JSON.Data.ok = FALSE; END IF;"
    )
    field = dw._stmt_to_dw_field(stmts[0])
    assert field is not None
    assert "if (" in field


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def test_validator_supported_mapping() -> None:
    stmts = _parse_body(
        """
SET OutputRoot.JSON.Data.id = InputRoot.JSON.Data.orderId;
PROPAGATE TO TERMINAL 'out' ENVIRONMENT PATH;
"""
    )
    result = validate_statements(stmts)
    assert result.supported
    assert not any(issue.severity == "error" for issue in result.issues)


def test_validator_raw_statement_flagged() -> None:
    stmts = _parse_body("UNKNOWN STATEMENT xyz;")
    result = validate_statements(stmts)
    assert not result.supported
    assert any(issue.construct == "RAW" for issue in result.issues)


def test_coverage_registry_loaded() -> None:
    summary = coverage_summary()
    assert summary["statements"]["supported"] > 20
    assert is_supported("statements", "SET")
    assert is_supported("functions", "TRIM")


# ---------------------------------------------------------------------------
# Enterprise pattern batch — complex module body
# ---------------------------------------------------------------------------
ENTERPRISE_PATTERNS = [
    "DECLARE orderId CHARACTER InputRoot.JSON.Data.orderId;",
    "SET Environment.Variables.orderId = InputRoot.JSON.Data.orderId;",
    "SET OutputRoot.JSON.Data.orderId = InputRoot.JSON.Data.orderId;",
    "CREATE FIELD OutputRoot.JSON.Data.lineItems;",
    "CREATE LASTCHILD OF OutputRoot.JSON.Data.lineItems TYPE LineItem NAME 'item';",
    "MOVE InputRoot.JSON.Data.customer TO OutputRoot.JSON.Data.customer;",
    "IF EXISTS(InputRoot.JSON.Data.discount) THEN SET OutputRoot.JSON.Data.discount = InputRoot.JSON.Data.discount; END IF;",
    "SET OutputRoot.JSON.Data.total = COALESCE(InputRoot.JSON.Data.total, 0);",
    "SET OutputRoot.JSON.Data.upperName = UPPER(InputRoot.JSON.Data.name);",
    "SET OutputRoot.JSON.Data.created = CURRENT_TIMESTAMP;",
    "CASE InputRoot.JSON.Data.status WHEN 'NEW' THEN SET OutputRoot.JSON.Data.code = 1; ELSE SET OutputRoot.JSON.Data.code = 0; END CASE;",
    "FOR item AS InputRoot.JSON.Data.items[] DO SET OutputRoot.JSON.Data.count = item.qty; END FOR;",
    "CALL Enrichment.ApplyRules();",
    "PROPAGATE TO TERMINAL 'out' ENVIRONMENT PATH;",
    "RETURN TRUE;",
]


@pytest.mark.parametrize("line", ENTERPRISE_PATTERNS)
def test_enterprise_pattern_parses(line: str) -> None:
    stmts = _parse_body(line)
    assert stmts
    kind = effective_kind(stmts[0])
    assert kind != "RAW", f"Unparsed enterprise line: {line}"


def test_enterprise_module_classifies(tmp_path: Path) -> None:
    body = "\n".join(f"  {line}" for line in ENTERPRISE_PATTERNS)
    project, node = _project(tmp_path, body)
    graph = ComputeDecisionEngine().classify(node, project)
    assert graph.operations
    assert graph.confidence >= 0.5
    kinds = {op.statement_kind for op in graph.operations}
    assert "MAPPING_BATCH" in kinds
    assert "PROPAGATE" in kinds or "flow-ref" in {op.processor_type for op in graph.operations}
