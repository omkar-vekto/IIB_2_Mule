"""Adapt java_apis.yaml records into JavaKnowledgeEntry objects."""
from __future__ import annotations

from typing import Any

from migration.iib.knowledge.models.base import (
    ArtifactType,
    AutomationLevel,
    ConfidenceRule,
    ManualReviewCondition,
    MigrationStatus,
)
from migration.iib.knowledge.models.java_knowledge import JavaKnowledgeEntry, JavaMigrationStrategy


def _automation_level(raw: str | None) -> AutomationLevel:
    if not raw:
        return AutomationLevel.PARTIAL
    try:
        return AutomationLevel(raw.upper())
    except ValueError:
        return AutomationLevel.PARTIAL


def _migration_status(raw: str | None) -> MigrationStatus:
    if not raw:
        return MigrationStatus.PARTIAL
    try:
        return MigrationStatus(raw.lower())
    except ValueError:
        return MigrationStatus.PARTIAL


def _strategy(raw: str | None) -> JavaMigrationStrategy:
    if not raw:
        return JavaMigrationStrategy.MANUAL_MIGRATION
    try:
        return JavaMigrationStrategy(raw.lower())
    except ValueError:
        return JavaMigrationStrategy.MANUAL_MIGRATION


def java_api_entry_from_yaml(record: dict[str, Any]) -> JavaKnowledgeEntry:
    api_name = record.get("api_name", "")
    package_pattern = record.get("package_pattern", "")
    package = record.get("package", "")
    artifact_id = api_name or package_pattern or package or record.get("display_name", "java_api")
    manual_review = [
        ManualReviewCondition(
            condition=item.get("condition", ""),
            reason=item.get("reason", ""),
            severity=item.get("severity", "warning"),
        )
        for item in record.get("manual_review_conditions", [])
    ]
    return JavaKnowledgeEntry(
        artifact_id=artifact_id,
        artifact_type=ArtifactType.JAVA,
        display_name=record.get("display_name", artifact_id),
        description=record.get("description", record.get("purpose", "")),
        supported_versions=record.get("supported_versions", ["11", "12", "13"]),
        automation_level=_automation_level(record.get("automation_level")),
        confidence=float(record.get("confidence", 0.75)),
        migration_status=_migration_status(record.get("migration_status")),
        manual_review_conditions=manual_review,
        tags=list(record.get("tags", [])),
        categories=list(record.get("categories", [])),
        api_name=api_name,
        package=package,
        package_pattern=package_pattern,
        purpose=record.get("purpose", ""),
        runtime_behaviour=record.get("runtime_behaviour", ""),
        migration_strategy=_strategy(record.get("migration_strategy")),
        mule_equivalent=record.get("mule_equivalent", ""),
        replacement_class=record.get("replacement_class", ""),
        automatic_migration_supported=bool(record.get("automatic_migration_supported", False)),
        helper_class_rules=list(record.get("helper_class_rules", [])),
        dependency_requirements=list(record.get("dependency_requirements", [])),
        validation_rules=list(record.get("validation_rules", [])),
        confidence_rules=[
            ConfidenceRule(
                name="api_confidence",
                condition=f"api={artifact_id}",
                score=float(record.get("confidence", 0.75)),
                reason=record.get("purpose", ""),
            )
        ],
        remediation_notes=list(record.get("remediation_notes", [])),
        detection_patterns=list(record.get("detection_patterns", [])),
        metadata=record,
    )
