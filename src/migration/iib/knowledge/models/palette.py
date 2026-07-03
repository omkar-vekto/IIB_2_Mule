"""Palette-specific knowledge entry for IBM message flow nodes."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from migration.iib.knowledge.models.base import (
    ArtifactType,
    AutomationLevel,
    ConfidenceRule,
    KnowledgeEntry,
    ManualReviewCondition,
    MigrationStatus,
)


class PropertyDefinition(BaseModel):
    name: str
    property_type: str = "string"
    required: bool = False
    default_value: Any | None = None
    description: str = ""


class PropertyValidationRule(BaseModel):
    property_name: str
    rule: str
    message: str
    severity: str = "error"


class TransactionBehaviour(BaseModel):
    supported: bool = False
    modes: list[str] = Field(default_factory=list)
    mule_mapping: dict[str, str] = Field(default_factory=dict)
    notes: str = ""


class ErrorBehaviour(BaseModel):
    propagates_errors: bool = True
    error_terminals: list[str] = Field(default_factory=list)
    mule_pattern: str = ""
    notes: str = ""


class ConversionRule(BaseModel):
    name: str
    pattern: str = ""
    description: str = ""
    priority: int = 0


class IRTranslationRule(BaseModel):
    source_field: str
    target_field: str
    transform: str = ""
    notes: str = ""


class OperationGenerationRule(BaseModel):
    name: str
    trigger: str
    processor_type: str
    description: str = ""


class FallbackBehaviour(BaseModel):
    strategy: str = "logger"
    message: str = ""
    emit_comment: bool = True


class PaletteKnowledgeEntry(KnowledgeEntry):
    """Structured knowledge for an IBM palette node."""

    artifact_type: ArtifactType = ArtifactType.PALETTE
    iib_class: str = ""
    purpose: str = ""
    runtime_behaviour: str = ""
    supported_properties: list[PropertyDefinition] = Field(default_factory=list)
    required_properties: list[str] = Field(default_factory=list)
    optional_properties: list[str] = Field(default_factory=list)
    property_types: dict[str, str] = Field(default_factory=dict)
    default_values: dict[str, Any] = Field(default_factory=dict)
    validation_rules: list[PropertyValidationRule] = Field(default_factory=list)
    generated_mule_components: list[str] = Field(default_factory=list)
    required_connectors: list[str] = Field(default_factory=list)
    required_namespaces: list[str] = Field(default_factory=list)
    required_global_configurations: list[str] = Field(default_factory=list)
    required_dependencies: list[str] = Field(default_factory=list)
    transaction_behaviour: TransactionBehaviour = Field(default_factory=TransactionBehaviour)
    error_behaviour: ErrorBehaviour = Field(default_factory=ErrorBehaviour)
    conversion_rules: list[ConversionRule] = Field(default_factory=list)
    ir_translation_rules: list[IRTranslationRule] = Field(default_factory=list)
    operation_generation_rules: list[OperationGenerationRule] = Field(default_factory=list)
    confidence_rules: list[ConfidenceRule] = Field(default_factory=list)
    fallback_behaviour: FallbackBehaviour = Field(default_factory=FallbackBehaviour)
    manual_review_rules: list[ManualReviewCondition] = Field(default_factory=list)
    mule_equivalent: str = ""
    migration_pattern: str | None = None
    automatable: bool = True

    @classmethod
    def default_confidence_for_level(cls, level: AutomationLevel) -> float:
        return {
            AutomationLevel.FULL: 0.95,
            AutomationLevel.PARTIAL: 0.75,
            AutomationLevel.NONE: 0.4,
        }.get(level, 0.5)

    @classmethod
    def migration_status_for_level(cls, level: AutomationLevel, automatable: bool) -> MigrationStatus:
        if not automatable or level == AutomationLevel.NONE:
            return MigrationStatus.MANUAL
        if level == AutomationLevel.FULL:
            return MigrationStatus.SUPPORTED
        return MigrationStatus.PARTIAL
