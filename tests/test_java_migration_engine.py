"""Tests for the Enterprise Java Migration Engine."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from migration.iib.engines.migration_context import MigrationContext
from migration.iib.engines.palette_conversion_engine import PaletteConversionEngine
from migration.iib.ir.iib_ir_models import Flow, JavaAsset, MigrationProject, Node, NodeKind
from migration.iib.java.java_migration_analyzer import JavaMigrationAnalyzer
from migration.iib.java.java_plan_enricher import enrich_java_conversion_plan
from migration.iib.knowledge.adapters.java_api_adapter import java_api_entry_from_yaml
from migration.iib.knowledge.java_api_registry import JavaApiRegistry
from migration.iib.knowledge.loader import KnowledgeLoader
from migration.iib.knowledge.models.base import ArtifactType
from migration.iib.knowledge.models.conversion_plan import ConversionPlan, PlannedProcessor
from migration.iib.knowledge.models.java_knowledge import JavaMigrationStrategy
from migration.iib.knowledge.registry import KnowledgeRegistry


SAMPLE_JAVA = """package com.example.order;

import com.ibm.broker.plugin.MbMessage;
import com.ibm.broker.plugin.MbMessageAssembly;
import com.ibm.broker.plugin.MbElement;
import java.sql.Connection;
import java.sql.PreparedStatement;

public class OrderTransform {
    public void evaluate(MbMessageAssembly assembly) throws Exception {
        MbMessage inMessage = assembly.getMessage();
        MbElement root = inMessage.getRootElement();
        String orderId = root.getFirstElementByPath("XMLNSC/Order/Id").getValueAsString();
        Connection conn = null;
        PreparedStatement stmt = null;
    }
}
"""

NO_IBM_JAVA = """package com.example.util;

public class StringUtil {
    public static String normalize(String value) {
        return value == null ? "" : value.trim();
    }
}
"""


@pytest.fixture
def registry() -> JavaApiRegistry:
    return KnowledgeLoader().java_apis


def test_java_knowledge_entry_from_yaml() -> None:
    entry = java_api_entry_from_yaml(
        {
            "api_name": "MbMessage",
            "package": "com.ibm.broker.plugin",
            "purpose": "Core message access",
            "migration_strategy": "generate_wrapper",
            "mule_equivalent": "org.mule.runtime.api.message.Message",
            "confidence": 0.75,
        }
    )
    assert entry.artifact_type == ArtifactType.JAVA
    assert entry.api_name == "MbMessage"
    assert entry.migration_strategy == JavaMigrationStrategy.GENERATE_WRAPPER


def test_registry_detects_mbmessage(registry: JavaApiRegistry) -> None:
    entries = registry.detect_in_source(SAMPLE_JAVA)
    names = {entry.api_name for entry in entries}
    assert "MbMessage" in names
    assert "MbMessageAssembly" in names
    assert "MbElement" in names


def test_registry_resolve_ibm_package(registry: JavaApiRegistry) -> None:
    entry = registry.resolve_import("com.ibm.broker.plugin.MbMessage")
    assert entry is not None


def test_analyzer_detects_ibm_apis(tmp_path: Path, registry: JavaApiRegistry) -> None:
    path = tmp_path / "OrderTransform.java"
    path.write_text(SAMPLE_JAVA, encoding="utf-8")
    analysis = JavaMigrationAnalyzer(registry).analyze_source_file(path)
    assert analysis.api_usages
    assert any(usage.api_name == "MbMessage" for usage in analysis.api_usages)
    assert "database" in analysis.features
    assert "javacompute_entrypoint" in analysis.features


def test_analyzer_no_ibm_keeps_helper(tmp_path: Path, registry: JavaApiRegistry) -> None:
    path = tmp_path / "StringUtil.java"
    path.write_text(NO_IBM_JAVA, encoding="utf-8")
    analysis = JavaMigrationAnalyzer(registry).analyze_source_file(path)
    assert analysis.overall_strategy == JavaMigrationStrategy.KEEP_JAVA_HELPER.value
    assert analysis.confidence >= 0.8
    assert not analysis.api_usages


def test_analyzer_helper_class_plan(tmp_path: Path, registry: JavaApiRegistry) -> None:
    path = tmp_path / "OrderTransform.java"
    path.write_text(SAMPLE_JAVA, encoding="utf-8")
    analysis = JavaMigrationAnalyzer(registry).analyze_source_file(path)
    assert analysis.helper_plans
    helper = analysis.helper_plans[0]
    assert helper.class_name.endswith("MuleAdapter")
    assert helper.mule_invocation.get("processor_type") == "java:invoke-static"


def test_analyzer_dependency_recommendations(tmp_path: Path, registry: JavaApiRegistry) -> None:
    path = tmp_path / "OrderTransform.java"
    path.write_text(SAMPLE_JAVA, encoding="utf-8")
    analysis = JavaMigrationAnalyzer(registry).analyze_source_file(path)
    assert analysis.dependencies


def test_analyzer_validation_reflection(tmp_path: Path, registry: JavaApiRegistry) -> None:
    source = SAMPLE_JAVA + "\nClass.forName(\"com.example.Legacy\");\n"
    path = tmp_path / "Reflect.java"
    path.write_text(source, encoding="utf-8")
    analysis = JavaMigrationAnalyzer(registry).analyze_source_file(path)
    assert any("reflection" in issue for issue in analysis.validation_issues)


def test_migration_strategy_classification(tmp_path: Path, registry: JavaApiRegistry) -> None:
    path = tmp_path / "OrderTransform.java"
    path.write_text(SAMPLE_JAVA, encoding="utf-8")
    analysis = JavaMigrationAnalyzer(registry).analyze_source_file(path)
    strategies = {decision.strategy for decision in analysis.decisions}
    assert JavaMigrationStrategy.GENERATE_WRAPPER.value in strategies or JavaMigrationStrategy.JAVA_MODULE.value in strategies


def test_knowledge_registry_java_api() -> None:
    reg = KnowledgeRegistry()
    entry = reg.get_java_api("MbMessage")
    assert entry is not None
    assert reg.get("MbMessage", ArtifactType.JAVA) is not None


def test_conversion_plan_enrichment(tmp_path: Path) -> None:
    java_path = tmp_path / "OrderTransform.java"
    java_path.write_text(SAMPLE_JAVA, encoding="utf-8")
    asset = JavaAsset(
        source_file=str(java_path),
        package="com.example.order",
        classes=["OrderTransform"],
        methods=["evaluate"],
        imports=[
            "com.ibm.broker.plugin.MbMessage",
            "com.ibm.broker.plugin.MbMessageAssembly",
            "java.sql.Connection",
        ],
        uses_mb_api=True,
    )
    node = Node(
        id="j1",
        name="OrderJava",
        kind=NodeKind.JAVA_COMPUTE,
        configuration={"javaClass": "com.example.order.OrderTransform"},
    )
    project = MigrationProject(
        name="java-test",
        project_path=str(tmp_path),
        flows=[Flow(name="Flow", nodes=[node])],
        java_assets=[asset],
    )
    context = MigrationContext(project=project)
    plan = PaletteConversionEngine().convert(node, context)
    assert plan is not None
    assert plan.metadata.get("java_migration")
    assert plan.metadata.get("java_strategy")
    assert plan.processors[0].metadata.get("helper_class_plans")
    assert any(task.scope == "java" for task in plan.validation_tasks)


def test_enrich_plan_backward_compatible() -> None:
    node = Node(
        id="j2",
        name="SimpleJava",
        kind=NodeKind.JAVA_COMPUTE,
        configuration={"javaClass": "com.example.Transform"},
    )
    plan = ConversionPlan.empty("JavaCompute", ArtifactType.PALETTE)
    plan.processors.append(
        PlannedProcessor(processor_type="java:invoke-static", name="SimpleJava")
    )
    context = MigrationContext(project=MigrationProject(name="app", project_path="."))
    enriched = enrich_java_conversion_plan(plan, node, context)
    assert enriched.metadata.get("java_migration")
    assert enriched.processors[0].processor_type == "java:invoke-static"
