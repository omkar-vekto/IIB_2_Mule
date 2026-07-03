"""Adapt message_trees.yaml records into MessageTreeKnowledgeEntry objects."""
from __future__ import annotations

from typing import Any

from migration.iib.knowledge.models.base import (
    ArtifactType,
    AutomationLevel,
    ConfidenceRule,
    ManualReviewCondition,
    MigrationStatus,
)
from migration.iib.knowledge.models.message_tree import (
    MessageTreeKnowledgeEntry,
    TreeMutability,
    TreeScope,
)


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


def _scope(raw: str | None) -> TreeScope:
    if not raw:
        return TreeScope.MESSAGE
    try:
        return TreeScope(raw.lower())
    except ValueError:
        return TreeScope.MESSAGE


def _mutability(raw: str | None) -> TreeMutability:
    if not raw:
        return TreeMutability.READ_WRITE
    try:
        return TreeMutability(raw.lower())
    except ValueError:
        return TreeMutability.READ_WRITE


def message_tree_entry_from_yaml(record: dict[str, Any]) -> MessageTreeKnowledgeEntry:
    tree_name = record["tree_name"]
    domain = record.get("domain")
    artifact_id = f"{tree_name}.{domain}" if domain else tree_name
    manual_review = [
        ManualReviewCondition(
            condition=item.get("condition", ""),
            reason=item.get("reason", ""),
            severity=item.get("severity", "warning"),
        )
        for item in record.get("manual_review_conditions", [])
    ]
    return MessageTreeKnowledgeEntry(
        artifact_id=artifact_id,
        artifact_type=ArtifactType.MESSAGE_TREE,
        display_name=record.get("display_name", artifact_id),
        description=record.get("description", record.get("purpose", "")),
        supported_versions=record.get("supported_versions", ["11", "12", "13"]),
        automation_level=_automation_level(record.get("automation_level")),
        confidence=float(record.get("confidence", 0.85)),
        migration_status=_migration_status(record.get("migration_status")),
        manual_review_conditions=manual_review,
        tree_name=tree_name,
        domain=domain,
        purpose=record.get("purpose", ""),
        runtime_behaviour=record.get("runtime_behaviour", ""),
        read_semantics=record.get("read_semantics", ""),
        write_semantics=record.get("write_semantics", ""),
        scope=_scope(record.get("scope")),
        lifetime=record.get("lifetime", "message"),
        mutability=_mutability(record.get("mutability")),
        transport_effects=list(record.get("transport_effects", [])),
        payload_effects=list(record.get("payload_effects", [])),
        mule_equivalent=record.get("mule_equivalent", ""),
        mule_expression_template=record.get("mule_expression_template", ""),
        output_mime_type=record.get("output_mime_type"),
        validation_rules=list(record.get("validation_rules", [])),
        confidence_rules=[
            ConfidenceRule(
                name="knowledge_confidence",
                condition=f"tree={artifact_id}",
                score=float(record.get("confidence", 0.85)),
                reason=record.get("purpose", ""),
            )
        ],
        manual_review_rules=manual_review,
        lookup_aliases=list(record.get("lookup_aliases", [])),
        supported=bool(record.get("supported", True)),
        metadata=record,
    )
