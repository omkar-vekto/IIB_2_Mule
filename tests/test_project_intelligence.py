"""Tests for the Enterprise Project Intelligence Engine."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from migration.iib.engines.migration_context import MigrationContext
from migration.iib.engines.palette_conversion_engine import PaletteConversionEngine
from migration.iib.generators.esql_resolver import link_compute_nodes
from migration.iib.intelligence.project_intelligence_engine import build_project_intelligence
from migration.iib.ir.iib_ir_models import Flow, JavaAsset, MigrationProject, Node, NodeKind
from migration.iib.parsers.esql_parser import ESQLParser


ESQL = """CREATE COMPUTE MODULE OrderModule
CREATE PROCEDURE MapOrder() BEGIN
  SET OutputRoot.JSON.Data.id = InputRoot.JSON.Data.id;
END;
END MODULE;
"""


def _enterprise_project(tmp_path: Path) -> MigrationProject:
    esql_path = tmp_path / "OrderModule.esql"
    esql_path.write_text(ESQL, encoding="utf-8")
    java_path = tmp_path / "OrderHelper.java"
    java_path.write_text(
        """package com.example;
import com.ibm.broker.plugin.MbMessage;
public class OrderHelper { public void run(MbMessage msg) {} }
""",
        encoding="utf-8",
    )
    transformation = ESQLParser().parse(esql_path)
    flow_a = Flow(
        name="OrderIn",
        nodes=[
            Node(name="MQ Input", kind=NodeKind.MQ_INPUT, configuration={"queueName": "ORDER.IN"}),
            Node(
                name="Map Order",
                kind=NodeKind.COMPUTE,
                configuration={"computeExpression": "esql:routine:OrderModule.MapOrder"},
            ),
        ],
    )
    flow_b = Flow(
        name="OrderOut",
        nodes=[
            Node(name="MQ Output", kind=NodeKind.MQ_OUTPUT, configuration={"queueName": "ORDER.OUT"}),
            Node(name="Java Step", kind=NodeKind.JAVA_COMPUTE, configuration={"javaClass": "com.example.OrderHelper"}),
        ],
    )
    subflow = Flow(
        name="SharedSubflow",
        nodes=[Node(name="Trace", kind=NodeKind.TRACE, configuration={})],
    )
    project = MigrationProject(
        name="EnterpriseApp",
        project_path=str(tmp_path),
        flows=[flow_a, flow_b],
        subflows=[subflow],
        transformations=[transformation],
        java_assets=[
            JavaAsset(
                source_file=str(java_path),
                package="com.example",
                classes=["OrderHelper"],
                uses_mb_api=True,
                imports=["com.ibm.broker.plugin.MbMessage"],
            )
        ],
        source_files=[str(esql_path), str(java_path)],
    )
    link_compute_nodes(project)
    return project


def test_artifact_inventory(tmp_path: Path) -> None:
    project = _enterprise_project(tmp_path)
    enriched = build_project_intelligence(project)
    graph = enriched.project_graph
    assert graph is not None
    kinds = {item.kind for item in graph.artifacts}
    assert "flow" in kinds
    assert "esql" in kinds
    assert "java" in kinds
    assert "queue" in kinds
    assert len(graph.artifacts) >= 8


def test_dependency_graph_links_compute_to_esql(tmp_path: Path) -> None:
    project = build_project_intelligence(_enterprise_project(tmp_path))
    graph = project.project_graph
    assert graph is not None
    esql_edges = [edge for edge in graph.dependencies if edge.dependency_type == "uses_esql"]
    assert esql_edges
    assert any("OrderModule" in (graph.artifact(edge.target_id).name if graph.artifact(edge.target_id) else "") for edge in esql_edges)


def test_transport_links(tmp_path: Path) -> None:
    project = build_project_intelligence(_enterprise_project(tmp_path))
    graph = project.project_graph
    assert graph is not None
    assert graph.transport_links
    queues = {link.name for link in graph.transport_links if link.kind == "MQ"}
    assert "ORDER.IN" in queues or "ORDER.OUT" in queues


def test_shared_asset_detection(tmp_path: Path) -> None:
    project = _enterprise_project(tmp_path)
    project.flows.append(
        Flow(
            name="OrderCopy",
            nodes=[
                Node(
                    name="Map Again",
                    kind=NodeKind.COMPUTE,
                    configuration={"computeExpression": "esql:routine:OrderModule.MapOrder"},
                )
            ],
        )
    )
    link_compute_nodes(project)
    enriched = build_project_intelligence(project)
    plan = enriched.project_migration_plan
    assert plan is not None
  # shared esql when same module used twice
    shared = [item for item in plan.shared_assets if item.kind == "esql"]
    assert shared
    assert shared[0].reuse_count >= 2


def test_migration_plan_phases(tmp_path: Path) -> None:
    project = build_project_intelligence(_enterprise_project(tmp_path))
    plan = project.project_migration_plan
    assert plan is not None
    assert plan.migration_order
    assert plan.phases
    assert plan.confidence > 0


def test_risk_analysis_unused_java(tmp_path: Path) -> None:
    project = _enterprise_project(tmp_path)
    project.java_assets.append(
        JavaAsset(source_file="unused.java", package="com.example", classes=["Unused"], uses_mb_api=False)
    )
    enriched = build_project_intelligence(project)
    plan = enriched.project_migration_plan
    assert plan is not None
    assert any(risk.category == "dead_artifact" for risk in plan.risks)


def test_risk_high_risk_java(tmp_path: Path) -> None:
    project = build_project_intelligence(_enterprise_project(tmp_path))
    plan = project.project_migration_plan
    assert plan is not None
    assert any(risk.category == "high_risk_java" for risk in plan.risks)


def test_project_metadata_summary(tmp_path: Path) -> None:
    project = build_project_intelligence(_enterprise_project(tmp_path))
    summary = project.metadata.get("project_intelligence", {})
    assert summary.get("artifact_count", 0) > 0
    assert "confidence" in summary


def test_conversion_plan_project_context_enrichment(tmp_path: Path) -> None:
    project = build_project_intelligence(_enterprise_project(tmp_path))
    context = MigrationContext(project=project)
    PaletteConversionEngine().convert_project(context)
    compute = next(node for flow in project.flows for node in flow.nodes if node.kind == NodeKind.COMPUTE)
    assert compute.conversion_plan is not None
    assert compute.conversion_plan.metadata.get("project_context")
    assert "shared_assets" in compute.conversion_plan.metadata["project_context"]


def test_backward_compatible_ir_fields(tmp_path: Path) -> None:
    project = MigrationProject(name="legacy", project_path=str(tmp_path), flows=[])
    enriched = build_project_intelligence(project)
    assert enriched.project_graph is not None
    assert enriched.project_migration_plan is not None
    assert enriched.flows == []
