"""IBM Java API knowledge model for the Java Migration Engine."""
from __future__ import annotations

from enum import Enum

from pydantic import Field

from migration.iib.knowledge.models.base import (
    ArtifactType,
    AutomationLevel,
    ConfidenceRule,
    KnowledgeEntry,
    ManualReviewCondition,
)


class JavaMigrationStrategy(str, Enum):
    KEEP_JAVA_HELPER = "keep_java_helper"
    CONVERT_TO_DATAWEAVE = "convert_to_dataweave"
    REPLACE_MULE_CONNECTOR = "replace_mule_connector"
    REPLACE_MULE_PROCESSOR = "replace_mule_processor"
    JAVA_MODULE = "java_module"
    GENERATE_WRAPPER = "generate_wrapper"
    MANUAL_MIGRATION = "manual_migration"


class JavaKnowledgeEntry(KnowledgeEntry):
    """Knowledge record for an IBM Java API, package, or migration pattern."""

    artifact_type: ArtifactType = ArtifactType.JAVA
    api_name: str = ""
    package: str = ""
    package_pattern: str = ""
    purpose: str = ""
    runtime_behaviour: str = ""
    migration_strategy: JavaMigrationStrategy = JavaMigrationStrategy.MANUAL_MIGRATION
    mule_equivalent: str = ""
    replacement_class: str = ""
    automatic_migration_supported: bool = False
    helper_class_rules: list[str] = Field(default_factory=list)
    dependency_requirements: list[str] = Field(default_factory=list)
    validation_rules: list[str] = Field(default_factory=list)
    confidence_rules: list[ConfidenceRule] = Field(default_factory=list)
    manual_review_conditions: list[ManualReviewCondition] = Field(default_factory=list)
    remediation_notes: list[str] = Field(default_factory=list)
    detection_patterns: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)

    @property
    def lookup_key(self) -> str:
        if self.api_name:
            return self.api_name
        return self.package_pattern or self.package or self.artifact_id

    def matches_import(self, import_path: str) -> bool:
        if self.package_pattern:
            pattern = self.package_pattern.rstrip(".*")
            return import_path.startswith(pattern)
        if self.package:
            return import_path == self.package or import_path.startswith(f"{self.package}.")
        return self.api_name and import_path.endswith(f".{self.api_name}")

    def matches_source(self, source: str) -> bool:
        if self.api_name and self.api_name in source:
            return True
        for pattern in self.detection_patterns:
            if pattern in source:
                return True
        return False
