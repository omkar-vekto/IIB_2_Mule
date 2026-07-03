"""Tests for the Enterprise Message Tree Knowledge Engine."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from migration.iib.engines.migration_context import MigrationContext
from migration.iib.engines.palette_conversion_engine import PaletteConversionEngine
from migration.iib.generators.esql_resolver import link_compute_nodes
from migration.iib.ir.iib_ir_models import Flow, MigrationProject, Node, NodeKind
from migration.iib.knowledge.adapters.message_tree_adapter import message_tree_entry_from_yaml
from migration.iib.knowledge.loader import KnowledgeLoader
from migration.iib.knowledge.message_tree_registry import MessageTreeRegistry
from migration.iib.knowledge.models.base import ArtifactType
from migration.iib.knowledge.models.message_tree import TreeOperationKind
from migration.iib.knowledge.registry import KnowledgeRegistry
from migration.iib.parsers.esql_parser import ESQLParser
from migration.iib.semantic.message_tree_enricher import MessageTreeValidator


@pytest.fixture
def registry() -> MessageTreeRegistry:
    return KnowledgeLoader().message_trees


def test_message_tree_entry_from_yaml() -> None:
    entry = message_tree_entry_from_yaml(
        {
            "tree_name": "OutputRoot",
            "domain": "XMLNSC",
            "display_name": "XML Output",
            "purpose": "Write XML response",
            "mule_equivalent": "DataWeave output",
            "mule_expression_template": "payload",
            "output_mime_type": "application/xml",
            "confidence": 0.98,
        }
    )
    assert entry.artifact_type == ArtifactType.MESSAGE_TREE
    assert entry.lookup_key == "OutputRoot.XMLNSC"
    assert entry.output_mime_type == "application/xml"


def test_registry_resolve_output_xmlnsc(registry: MessageTreeRegistry) -> None:
    entry = registry.resolve_path("OutputRoot.XMLNSC.Response.Code")
    assert entry is not None
    assert entry.domain == "XMLNSC"
    assert entry.mule_equivalent == "DataWeave output"
    assert registry.classify_operation("OutputRoot.XMLNSC.Field", "write") == TreeOperationKind.PAYLOAD_WRITE


def test_registry_resolve_environment(registry: MessageTreeRegistry) -> None:
    entry = registry.resolve_path("Environment.Variables.customerId")
    assert entry is not None
    assert entry.tree_name == "Environment"
    assert registry.classify_operation("Environment.Variables.customerId", "write") == TreeOperationKind.VARIABLE_WRITE
    assert registry.mule_expression("Environment.Variables.customerId").startswith("vars")


def test_registry_resolve_mqmd(registry: MessageTreeRegistry) -> None:
    entry = registry.resolve_path("InputRoot.MQMD.MsgId")
    assert entry is not None
    assert registry.classify_operation("InputRoot.MQMD.MsgId", "read") == TreeOperationKind.TRANSPORT_METADATA_READ


def test_registry_resolve_json_input(registry: MessageTreeRegistry) -> None:
    entry = registry.resolve_path("InputRoot.JSON.Data.orderId")
    assert entry is not None
    assert entry.domain == "JSON"
    assert registry.mule_expression("InputRoot.JSON.Data.orderId") == "payload.orderId"


def test_registry_resolve_http_headers(registry: MessageTreeRegistry) -> None:
    entry = registry.resolve_path("InputRoot.HTTPInputHeader.Content-Type")
    assert entry is not None
    assert registry.classify_operation("InputRoot.HTTPInputHeader.Content-Type", "read") == TreeOperationKind.HEADER_READ


def test_registry_resolve_exception_list(registry: MessageTreeRegistry) -> None:
    assert registry.classify_operation("ExceptionList.Message", "read") == TreeOperationKind.ERROR_INFORMATION


def test_registry_resolve_dfdl_mrm(registry: MessageTreeRegistry) -> None:
    dfdl = registry.get_tree("InputRoot", "DFDL")
    mrm = registry.get_tree("OutputRoot", "MRM")
    assert dfdl is not None
    assert mrm is not None
    assert dfdl.confidence < 0.8
    assert mrm.requires_manual_review()


def test_enrich_reference_output_xml(registry: MessageTreeRegistry) -> None:
    ref = MessageTreeValidator(registry).enrich_reference("OutputRoot.XMLNSC.Response", "write")
    assert ref.operation_kind == TreeOperationKind.PAYLOAD_WRITE.value
    assert ref.payload_effect is True
    assert ref.transport_effect is False
    assert ref.output_mime_type == "application/xml"


def test_enrich_reference_environment_no_payload(registry: MessageTreeRegistry) -> None:
    ref = MessageTreeValidator(registry).enrich_reference("Environment.Variables.traceId", "write")
    assert ref.operation_kind == TreeOperationKind.VARIABLE_WRITE.value
    assert ref.payload_effect is False
    assert ref.mule_equivalent == "vars"


def test_validate_unknown_domain(registry: MessageTreeRegistry) -> None:
    ref = MessageTreeValidator(registry).enrich_reference("InputRoot.UNKNOWN.Domain.Field", "read")
    assert "unknown_domain" in ref.validation_issues or ref.confidence < 0.9


def test_validate_input_root_write(registry: MessageTreeRegistry) -> None:
    issues = MessageTreeValidator(registry).validate_paths([], ["InputRoot.JSON.Data.field"])
    assert any("input_root_write_unsafe" in issue for issue in issues)


def test_knowledge_registry_message_tree_api() -> None:
    reg = KnowledgeRegistry()
    entry = reg.get_message_tree("Environment")
    assert entry is not None
    assert reg.resolve_message_tree_path("LocalEnvironment.Destination.MQ.queue") is not None
    listed = reg.message_trees.list_trees()
    assert any(item.tree_name == "Shared" for item in listed)


def _project(tmp_path: Path, esql: str) -> tuple[MigrationProject, Node]:
    esql_path = tmp_path / "TreeTest.esql"
    esql_path.write_text(
        f"""CREATE COMPUTE MODULE TreeTestModule
CREATE PROCEDURE Main() BEGIN
{esql}
END;
END MODULE;
""",
        encoding="utf-8",
    )
    transformation = ESQLParser().parse(esql_path)
    node = Node(
        id="tree-compute",
        name="TreeTest",
        kind=NodeKind.COMPUTE,
        configuration={"computeExpression": "esql:routine:TreeTestModule.Main"},
    )
    project = MigrationProject(
        name="tree-test",
        project_path=str(tmp_path),
        flows=[Flow(name="Flow", nodes=[node])],
        transformations=[transformation],
    )
    link_compute_nodes(project)
    return project, node


def test_operation_graph_message_tree_enrichment(tmp_path: Path) -> None:
    esql = """
  SET Environment.Variables.id = InputRoot.JSON.Data.customerId;
  SET OutputRoot.XMLNSC.Response.Id = Environment.Variables.id;
"""
    project, node = _project(tmp_path, esql)
    graph = node.compute_graph
    assert graph is not None
    assert graph.message_tree_summary
    assert graph.operations
    assert graph.operations[0].tree_semantics


def test_conversion_plan_message_tree_enrichment(tmp_path: Path) -> None:
    esql = """
  SET OutputRoot.JSON.Data.status = InputRoot.JSON.Data.status;
  SET Environment.Variables.audit = 'done';
"""
    project, node = _project(tmp_path, esql)
    context = MigrationContext(project=project)
    plan = PaletteConversionEngine().convert(node, context)
    assert plan is not None
    assert plan.metadata.get("message_tree_summary")
    assert plan.processors
    assert plan.processors[0].metadata.get("message_tree") or plan.processors[0].metadata.get("tree_semantics")


def test_loader_resolve_env_ref_uses_registry() -> None:
    loader = KnowledgeLoader()
    expr = loader.resolve_env_ref("Environment.Variables.customerId")
    assert expr.startswith("vars")
    expr2 = loader.resolve_env_ref("InputRoot.JSON.Data.field")
    assert expr2.startswith("payload")
