"""Adapt legacy nodes.yaml records into PaletteKnowledgeEntry objects."""
from __future__ import annotations

from typing import Any

from migration.iib.knowledge.models.base import (
    ArtifactType,
    AutomationLevel,
    ConfidenceRule,
    KnowledgeReference,
    ManualReviewCondition,
)
from migration.iib.knowledge.models.palette import (
    ConversionRule,
    ErrorBehaviour,
    FallbackBehaviour,
    OperationGenerationRule,
    PaletteKnowledgeEntry,
    PropertyDefinition,
    PropertyValidationRule,
    TransactionBehaviour,
)


def _automation_level(raw: str | None) -> AutomationLevel:
    if not raw:
        return AutomationLevel.PARTIAL
    try:
        return AutomationLevel(raw.upper())
    except ValueError:
        return AutomationLevel.PARTIAL


def _property_definitions(key_properties: list[str] | None) -> list[PropertyDefinition]:
    return [
        PropertyDefinition(name=name, property_type="string", required=False, description=f"IIB property {name}")
        for name in (key_properties or [])
    ]


def _transaction_behaviour(key_properties: list[str] | None) -> TransactionBehaviour:
    props = set(key_properties or [])
    if "transactionMode" not in props:
        return TransactionBehaviour(supported=False)
    return TransactionBehaviour(
        supported=True,
        modes=["automatic", "none"],
        mule_mapping={
            "automatic": "ALWAYS_BEGIN",
            "none": "NONE",
        },
        notes="Derived from nodes.yaml key_properties; detailed mapping in transactions.yaml",
    )


def _confidence_rules(level: AutomationLevel, automatable: bool) -> list[ConfidenceRule]:
    rules = [
        ConfidenceRule(
            name="automation_level",
            condition=f"automation_level={level.value}",
            score=PaletteKnowledgeEntry.default_confidence_for_level(level),
            reason=f"Automation level {level.value}",
        )
    ]
    if not automatable:
        rules.append(
            ConfidenceRule(
                name="not_automatable",
                condition="automatable=false",
                score=0.4,
                reason="Node marked as not automatable in knowledge base",
            )
        )
    return rules


def _manual_review_rules(level: AutomationLevel, automatable: bool) -> list[ManualReviewCondition]:
    rules: list[ManualReviewCondition] = []
    if level == AutomationLevel.PARTIAL:
        rules.append(
            ManualReviewCondition(
                condition="automation_level=PARTIAL",
                reason="Palette node has partial automation coverage",
                severity="warning",
            )
        )
    if not automatable or level == AutomationLevel.NONE:
        rules.append(
            ManualReviewCondition(
                condition="manual_migration_required",
                reason="Node requires manual migration or remediation",
                severity="error",
            )
        )
    return rules


def palette_entry_from_yaml(record: dict[str, Any], *, source: str = "knowledge/iib/nodes.yaml") -> PaletteKnowledgeEntry:
    """Map a legacy nodes.yaml record to a typed PaletteKnowledgeEntry."""
    iib_node = record.get("iib_node", "Unknown")
    iib_class = record.get("iib_class", "")
    category = record.get("category", "unknown")
    description = record.get("description", "")
    key_properties = list(record.get("key_properties") or [])
    automation_level = _automation_level(record.get("automation_level"))
    automatable = bool(record.get("automatable", True))
    mule_equivalent = record.get("mule_equivalent", "logger")
    mule_connector = record.get("mule_connector")
    mule_config_ref = record.get("mule_config_ref")
    migration_pattern = record.get("migration_pattern")

    confidence = PaletteKnowledgeEntry.default_confidence_for_level(automation_level)
    if not automatable:
        confidence = min(confidence, 0.4)

    conversion_rules: list[ConversionRule] = []
    if migration_pattern:
        conversion_rules.append(
            ConversionRule(
                name="migration_pattern",
                pattern=str(migration_pattern).strip(),
                description="Legacy YAML migration_pattern template",
                priority=0,
            )
        )

    operation_rules: list[OperationGenerationRule] = []
    if iib_node == "Compute":
        operation_rules.append(
            OperationGenerationRule(
                name="compute_operation_graph",
                trigger="compute_graph",
                processor_type="multi",
                description="Use ComputeDecisionEngine operation graph (Phase 1)",
            )
        )

    return PaletteKnowledgeEntry(
        artifact_id=iib_node,
        artifact_type=ArtifactType.PALETTE,
        display_name=iib_node,
        description=description,
        supported_versions=list(record.get("supported_versions") or ["11", "12", "13"]),
        automation_level=automation_level,
        confidence=confidence,
        tags=[category, iib_class] if iib_class else [category],
        categories=[category],
        migration_status=PaletteKnowledgeEntry.migration_status_for_level(automation_level, automatable),
        manual_review_conditions=_manual_review_rules(automation_level, automatable),
        references=[
            KnowledgeReference(
                source=source,
                locator=iib_node,
                description=f"IBM class {iib_class}" if iib_class else "Palette node catalog entry",
            )
        ],
        metadata={"legacy_record": record},
        iib_class=iib_class,
        purpose=description,
        runtime_behaviour=record.get("runtime_behaviour", ""),
        supported_properties=_property_definitions(key_properties),
        required_properties=list(record.get("required_properties") or []),
        optional_properties=key_properties,
        property_types={name: "string" for name in key_properties},
        validation_rules=[
            PropertyValidationRule(
                property_name=name,
                rule="present_or_default",
                message=f"Property {name} should be present or use a migration default",
                severity="warning",
            )
            for name in key_properties
        ],
        generated_mule_components=[mule_equivalent] if mule_equivalent else [],
        required_connectors=[mule_connector] if mule_connector else [],
        required_global_configurations=[mule_config_ref] if mule_config_ref else [],
        required_dependencies=[mule_connector] if mule_connector else [],
        transaction_behaviour=_transaction_behaviour(key_properties),
        error_behaviour=ErrorBehaviour(
            propagates_errors=category in {"error", "routing"},
            error_terminals=["failure", "catch"] if category == "error" else [],
            mule_pattern="error-handler" if category == "error" else "",
        ),
        conversion_rules=conversion_rules,
        operation_generation_rules=operation_rules,
        confidence_rules=_confidence_rules(automation_level, automatable),
        fallback_behaviour=FallbackBehaviour(
            strategy="logger" if automatable else "manual_review",
            message=f"Fallback for {iib_node}",
            emit_comment=True,
        ),
        manual_review_rules=_manual_review_rules(automation_level, automatable),
        mule_equivalent=mule_equivalent,
        migration_pattern=str(migration_pattern).strip() if migration_pattern else None,
        automatable=automatable,
    )
