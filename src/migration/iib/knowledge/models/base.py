"""Base knowledge entry model shared by all IBM artifact types."""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ArtifactType(str, Enum):
    PALETTE = "palette"
    ESQL = "esql"
    JAVA = "java"
    XSD = "xsd"
    WSDL = "wsdl"
    VALIDATION = "validation"
    CONNECTOR = "connector"
    RUNTIME = "runtime"
    BAR = "bar"
    MESSAGE_TREE = "message_tree"


class AutomationLevel(str, Enum):
    FULL = "FULL"
    PARTIAL = "PARTIAL"
    NONE = "NONE"


class MigrationStatus(str, Enum):
    SUPPORTED = "supported"
    PARTIAL = "partial"
    PLANNED = "planned"
    MANUAL = "manual"
    DEPRECATED = "deprecated"


class KnowledgeReference(BaseModel):
    source: str
    locator: str = ""
    description: str = ""


class ManualReviewCondition(BaseModel):
    condition: str
    reason: str
    severity: str = "warning"


class ConfidenceRule(BaseModel):
    name: str
    condition: str
    score: float
    reason: str = ""


class KnowledgeEntry(BaseModel):
    """Generic knowledge record for any IBM artifact type."""

    artifact_id: str
    artifact_type: ArtifactType
    display_name: str
    description: str = ""
    supported_versions: list[str] = Field(default_factory=lambda: ["11", "12", "13"])
    automation_level: AutomationLevel = AutomationLevel.PARTIAL
    confidence: float = 0.75
    tags: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    migration_status: MigrationStatus = MigrationStatus.PARTIAL
    manual_review_conditions: list[ManualReviewCondition] = Field(default_factory=list)
    references: list[KnowledgeReference] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    def supports_version(self, version: str) -> bool:
        if not self.supported_versions:
            return True
        normalized = version.strip()
        return any(
            normalized == candidate or normalized.startswith(candidate)
            for candidate in self.supported_versions
        )

    def requires_manual_review(self) -> bool:
        return (
            self.automation_level != AutomationLevel.FULL
            or self.migration_status in {MigrationStatus.MANUAL, MigrationStatus.PARTIAL}
            or bool(self.manual_review_conditions)
        )
