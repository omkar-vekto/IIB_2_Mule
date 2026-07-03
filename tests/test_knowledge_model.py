"""Tests for the knowledge object model, registry, and conversion plan."""
from __future__ import annotations

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from migration.iib.knowledge.adapters.palette_adapter import palette_entry_from_yaml
from migration.iib.knowledge.loader import KnowledgeLoader
from migration.iib.knowledge.models.conversion_plan import (
    ConversionPlan,
    PlannedDependency,
    PlannedGlobalConfig,
    PlannedProcessor,
)
from migration.iib.knowledge.models import (
    ArtifactType,
    AutomationLevel,
    KnowledgeEntry,
    PaletteKnowledgeEntry,
)
from migration.iib.knowledge.models.extension import (
    ESQLKnowledgeEntry,
    JavaKnowledgeEntry,
    XSDKnowledgeEntry,
)
from migration.iib.knowledge.registry import KnowledgeRegistry


def test_knowledge_entry_inheritance() -> None:
    assert issubclass(PaletteKnowledgeEntry, KnowledgeEntry)
    assert issubclass(ESQLKnowledgeEntry, KnowledgeEntry)
    assert issubclass(JavaKnowledgeEntry, KnowledgeEntry)
    assert issubclass(XSDKnowledgeEntry, KnowledgeEntry)


def test_palette_entry_from_yaml_record() -> None:
    record = {
        "iib_node": "MQInput",
        "iib_class": "ComIbmMQInputNode",
        "category": "input",
        "description": "Receives messages from an IBM MQ queue",
        "key_properties": ["queueName", "transactionMode"],
        "mule_equivalent": "ibm-mq:listener",
        "mule_connector": "mule-ibm-mq-connector",
        "mule_config_ref": "ibmMqConfig",
        "migration_pattern": '<ibm-mq:listener config-ref="{config}" destination="{queueName}"/>',
        "automation_level": "FULL",
        "automatable": True,
    }
    entry = palette_entry_from_yaml(record)
    assert entry.artifact_id == "MQInput"
    assert entry.artifact_type == ArtifactType.PALETTE
    assert entry.mule_equivalent == "ibm-mq:listener"
    assert "mule-ibm-mq-connector" in entry.required_connectors
    assert "ibmMqConfig" in entry.required_global_configurations
    assert entry.transaction_behaviour.supported is True
    assert entry.confidence >= 0.9
    assert entry.migration_status.value == "supported"
    assert entry.conversion_rules
    assert entry.conversion_rules[0].pattern.startswith("<ibm-mq:listener")


def test_palette_compute_has_operation_graph_rule() -> None:
    entry = palette_entry_from_yaml(
        {
            "iib_node": "Compute",
            "category": "transformation",
            "description": "ESQL compute",
            "key_properties": ["computeExpression"],
            "mule_equivalent": "ee:transform",
            "automation_level": "PARTIAL",
            "automatable": True,
        }
    )
    assert any(rule.name == "compute_operation_graph" for rule in entry.operation_generation_rules)


def test_registry_loads_palette_entries_from_yaml() -> None:
    registry = KnowledgeRegistry()
    mq = registry.get_palette("MQInput")
    assert mq is not None
    assert isinstance(mq, PaletteKnowledgeEntry)
    assert mq.iib_class == "ComIbmMQInputNode"
    assert mq.required_dependencies == ["mule-ibm-mq-connector"]


def test_registry_lookup_by_type_and_version() -> None:
    registry = KnowledgeRegistry()
    entry = registry.get("MQInput", ArtifactType.PALETTE, version="12")
    assert entry is not None
    assert entry.supports_version("12")


def test_registry_list_palette_by_category() -> None:
    registry = KnowledgeRegistry()
    inputs = registry.list_palette(category="input")
    assert inputs
    assert all("input" in entry.categories for entry in inputs)


def test_registry_caching() -> None:
    registry = KnowledgeRegistry()
    first = registry._palette_entries()
    second = registry._palette_entries()
    assert first is second
    registry.clear_cache()
    third = registry._palette_entries()
    assert third is not first


def test_registry_custom_registration() -> None:
    registry = KnowledgeRegistry()
    custom = PaletteKnowledgeEntry(
        artifact_id="CustomNode",
        display_name="CustomNode",
        description="Custom test node",
        mule_equivalent="logger",
        automation_level=AutomationLevel.FULL,
        confidence=0.99,
    )
    registry.register(custom)
    loaded = registry.get_palette("CustomNode")
    assert loaded is not None
    assert loaded.confidence == 0.99


def test_registry_connector_entry_from_yaml() -> None:
    registry = KnowledgeRegistry()
    conn = registry.get("ibm_mq", ArtifactType.CONNECTOR)
    assert conn is not None
    assert conn.artifact_type == ArtifactType.CONNECTOR


def test_conversion_plan_creation() -> None:
    plan = ConversionPlan.empty("MQInput", ArtifactType.PALETTE)
    assert plan.source_artifact_id == "MQInput"
    assert plan.processors == []
    plan.processors.append(
        PlannedProcessor(processor_type="ibm-mq:listener", name="MQ Input", confidence=0.95)
    )
    plan.global_configurations.append(
        PlannedGlobalConfig(config_type="ibm-mq:config", config_ref="ibmMqConfig", dedupe_key="ibm-mq")
    )
    plan.dependencies.append(
        PlannedDependency(
            group_id="com.mulesoft.connectors",
            artifact_id="mule-ibm-mq-connector",
            version="1.6.24",
            dedupe_key="mule-ibm-mq-connector",
        )
    )
    plan.add_warning("MQ_REVIEW", "Verify queue manager settings", artifact_ref="MQInput")
    assert len(plan.processors) == 1
    assert len(plan.warnings) == 1


def test_registry_create_conversion_plan_scaffold() -> None:
    registry = KnowledgeRegistry()
    plan = registry.create_conversion_plan("DotNETCompute", ArtifactType.PALETTE)
    assert plan.source_artifact_id == "DotNETCompute"
    assert plan.review_items or plan.confidence <= 0.5


def test_knowledge_loader_backward_compatibility() -> None:
    loader = KnowledgeLoader()
    assert loader.get_node("MQInput") is not None
    assert loader.get_mule_equivalent("MQInput") == "ibm-mq:listener"
    assert loader.get_migration_pattern("MQInput") is not None
    assert loader.is_automatable("MQInput") is True


def test_knowledge_loader_registry_delegation() -> None:
    loader = KnowledgeLoader()
    entry = loader.get_palette_knowledge("HTTPInput")
    assert entry is not None
    assert entry.artifact_id == "HTTPInput"
    assert loader.registry.get_palette("HTTPInput") is not None
    assert loader.registry.loader is loader


def test_knowledge_loader_legacy_api_unchanged_for_unknown_node() -> None:
    loader = KnowledgeLoader()
    assert loader.get_node("NotARealNode") is None
    assert loader.get_mule_equivalent("NotARealNode") == "logger"
    assert loader.get_automation_level("NotARealNode") == "NONE"
