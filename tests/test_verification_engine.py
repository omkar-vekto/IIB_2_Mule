"""Enterprise Reviewer & Verification Engine tests."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from migration.iib.engines.migration_context import MigrationContext
from migration.iib.engines.palette_conversion_engine import PaletteConversionEngine
from migration.iib.generators.esql_resolver import link_compute_nodes
from migration.iib.intelligence.project_intelligence_engine import build_project_intelligence
from migration.iib.ir.iib_ir_builder import IIBIRBuilder
from migration.iib.ir.iib_ir_models import (
    ComputeOperationGraph,
    ComputeSemanticOperation,
    Flow,
    MigrationProject,
    Node,
    NodeKind,
    Schema,
    Service,
    ServiceOperation,
)
from migration.iib.knowledge.models.base import ArtifactType
from migration.iib.knowledge.models.conversion_plan import ConversionPlan, ValidationTask
from migration.iib.knowledge.registry import KnowledgeRegistry
from migration.iib.verification.coverage_analyzer import CoverageAnalyzer
from migration.iib.verification.confidence_engine import ConfidenceEngine
from migration.iib.verification.evidence_engine import EvidenceEngine
from migration.iib.verification.validation_aggregator import ValidationAggregator
from migration.iib.parsers.esql_parser import ESQLParser
from migration.iib.verification.verification_engine import VerificationEngine, build_verification_report
from migration.iib.verification.verification_models import CoverageSummary


SAMPLE_MSGFLOW = """<?xml version="1.0" encoding="UTF-8"?>
<ecore:EPackage xmlns:ecore="http://www.eclipse.org/emf/2002/Ecore" xmlns:ComIbmComputeNode="ComIbmComputeNode" xmlns:ComIbmMQInputNode="ComIbmMQInputNode" name="OrderFlow">
  <ComIbmMQInputNode:MQInput xmi:version="2.0" location="10,10" queueName="ORDER.IN"/>
  <ComIbmComputeNode:Compute xmi:version="2.0" location="200,10" name="MapOrder" computeExpression="esql:routine:OrderModule.Main"/>
</ecore:EPackage>
"""

SAMPLE_ESQL = """CREATE COMPUTE MODULE OrderModule
CREATE FUNCTION Main() RETURNS BOOLEAN
BEGIN
  SET OutputRoot.JSON.Data.orderId = InputRoot.JSON.Data.orderId;
  RETURN TRUE;
END;
END MODULE;
"""


def _build_sample_project(tmp_path: Path) -> MigrationProject:
    esql_path = tmp_path / "OrderModule.esql"
    esql_path.write_text(SAMPLE_ESQL, encoding="utf-8")
    transformation = ESQLParser().parse(esql_path)
    compute = Node(
        id="compute-1",
        name="MapOrder",
        kind=NodeKind.COMPUTE,
        configuration={"computeExpression": "esql:routine:OrderModule.Main"},
    )
    mq = Node(id="mq-1", name="MQ Input", kind=NodeKind.MQ_INPUT, configuration={"queueName": "ORDER.IN"})
    project = MigrationProject(
        name=tmp_path.name,
        project_path=str(tmp_path),
        flows=[Flow(name="OrderFlow", nodes=[mq, compute])],
        transformations=[transformation],
        source_files=[str(esql_path)],
    )
    link_compute_nodes(project)
    build_project_intelligence(project)
    build_verification_report(project)
    return project


@pytest.fixture
def sample_project(tmp_path: Path) -> MigrationProject:
    return _build_sample_project(tmp_path)


def test_evidence_chain_builds_stages() -> None:
    engine = EvidenceEngine()
    node = Node(
        id="n1",
        name="MapOrder",
        kind=NodeKind.COMPUTE,
        compute_graph=ComputeOperationGraph(
            node_id="n1",
            node_name="MapOrder",
            operations=[
                ComputeSemanticOperation(
                    operation_id="op_001",
                    order=1,
                    processor_type="ee:transform",
                    statement_kind="MAPPING_BATCH",
                    confidence=0.95,
                    reason="mapping",
                    evidence="stmt[0]",
                )
            ],
            confidence=0.95,
        ),
    )
    plan = ConversionPlan.empty("Compute", ArtifactType.PALETTE)
    plan.add_processor(
        __import__(
            "migration.iib.knowledge.models.conversion_plan", fromlist=["PlannedProcessor"]
        ).PlannedProcessor(processor_type="ee:transform", name="transform")
    )
    chain = engine.chain_node(node, "OrderFlow", plan)
    stages = {e.stage for e in chain}
    assert "source" in stages
    assert "semantic" in stages
    assert "plan" in stages


def test_coverage_analyzer_node_coverage(sample_project: MigrationProject) -> None:
    coverage = CoverageAnalyzer().analyze(sample_project)
    categories = {c.category for c in coverage}
    assert "nodes" in categories
    assert "flows" in categories
    assert "compute" in categories
    assert "project" in categories
    node_cov = next(c for c in coverage if c.category == "nodes")
    assert node_cov.total >= 2


def test_coverage_summary_percentage() -> None:
    summary = CoverageSummary(category="test", total=10, covered=8, percentage=0.0)
    assert summary.percentage == 80.0


def test_confidence_engine_node_level() -> None:
    node = Node(
        name="Compute",
        kind=NodeKind.COMPUTE,
        compute_graph=ComputeOperationGraph(
            node_id="c1",
            node_name="Compute",
            operations=[],
            mixed_logic=True,
            confidence=0.7,
        ),
    )
    conf = ConfidenceEngine().node_confidence(node, "Flow")
    assert conf.score <= 0.75
    assert "mixed_logic" in conf.risk_factors


def test_validation_aggregator_collects_plan_tasks() -> None:
    node = Node(
        name="Db",
        kind=NodeKind.DATABASE,
        conversion_plan=ConversionPlan.empty("Database", ArtifactType.PALETTE),
    )
    node.conversion_plan.add_validation_task(
        ValidationTask(
            task_id="db:test",
            scope="connector",
            rule="missing_config",
            severity="warning",
            message="Config ref missing",
        )
    )
    project = MigrationProject(name="t", project_path=".", flows=[Flow(name="F", nodes=[node])])
    warnings, failures, manual = ValidationAggregator().collect_project_issues(project)
    assert any("missing_config" in w for w in warnings)


def test_verification_engine_produces_project_review(sample_project: MigrationProject) -> None:
    review = VerificationEngine().review(sample_project)
    assert review.project_name == sample_project.name
    assert review.migration_report.inventory["flows"] >= 1
    assert review.dashboard is not None
    assert review.dashboard.flow_count >= 1
    assert review.migration_report.confidence.score > 0


def test_build_verification_report_stores_metadata(sample_project: MigrationProject) -> None:
    build_verification_report(sample_project)
    assert "verification_report" in sample_project.metadata
    assert "verification_summary" in sample_project.metadata
    summary = sample_project.metadata["verification_summary"]
    assert "confidence" in summary
    assert "automation_percentage" in summary


def test_migration_report_json_export(sample_project: MigrationProject) -> None:
    review = build_verification_report(sample_project)
    payload = review.to_json_dict()
    text = json.dumps(payload)
    assert "migration_report" in text
    assert "dashboard" in text
    assert "evidence_index" in text


def test_artifact_reviewers_esql_and_schema(sample_project: MigrationProject) -> None:
    review = VerificationEngine().review(sample_project)
    kinds = {a.artifact_kind for a in review.artifact_reviews}
    assert "esql" in kinds


def test_flow_reviews_include_nodes(sample_project: MigrationProject) -> None:
    review = VerificationEngine().review(sample_project)
    assert review.flow_reviews
    assert review.flow_reviews[0].node_reviews
    assert review.flow_reviews[0].confidence.score > 0


def test_palette_plans_enrich_verification(tmp_path: Path) -> None:
    project = _build_sample_project(tmp_path)
    context = MigrationContext(project=project, registry=KnowledgeRegistry())
    PaletteConversionEngine().convert_project(context)
    build_verification_report(project)
    mq_node = next(n for f in project.flows for n in f.nodes if n.kind == NodeKind.MQ_INPUT)
    assert mq_node.conversion_plan is not None
    report = project.metadata["verification_report"]
    assert report["migration_report"]["inventory"]["nodes"] >= 2


def test_schema_service_in_verification(tmp_path: Path) -> None:
    xsd = tmp_path / "Order.xsd"
    xsd.write_text(
        """<?xml version="1.0"?><xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" targetNamespace="http://ex.com">
  <xs:complexType name="Order"><xs:sequence><xs:element name="id" type="xs:string"/></xs:sequence></xs:complexType>
</xs:schema>""",
        encoding="utf-8",
    )
    project = IIBIRBuilder().build(tmp_path)
    review = build_verification_report(project)
    schema_reviews = [a for a in review.artifact_reviews if a.artifact_kind == "xsd"]
    assert schema_reviews or project.schemas


def test_backward_compatibility_existing_tests_project_shape(sample_project: MigrationProject) -> None:
    assert sample_project.project_graph is not None
    assert sample_project.project_migration_plan is not None
    assert "verification_report" in sample_project.metadata
