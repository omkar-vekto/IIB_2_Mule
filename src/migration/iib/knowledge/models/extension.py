"""Extension-point knowledge entries for future migration engines."""
from __future__ import annotations

from pydantic import Field

from migration.iib.knowledge.models.base import ArtifactType, KnowledgeEntry


class ESQLKnowledgeEntry(KnowledgeEntry):
    """Extension point for ESQL function/pattern knowledge (future ESQL engine)."""

    artifact_type: ArtifactType = ArtifactType.ESQL
    esql_construct: str = ""
    mule_equivalent: str = ""


from migration.iib.knowledge.models.java_knowledge import JavaKnowledgeEntry  # noqa: E402, F401
from migration.iib.knowledge.models.schema_knowledge import (  # noqa: E402, F401
    DfdlMrmKnowledgeEntry,
    WSDLKnowledgeEntry,
    XSDKnowledgeEntry,
)


class ValidationKnowledgeEntry(KnowledgeEntry):
    """Extension point for validation rule catalogs (future validation engine)."""

    artifact_type: ArtifactType = ArtifactType.VALIDATION
    validation_scope: str = ""
    rule_expression: str = ""


class ConnectorKnowledgeEntry(KnowledgeEntry):
    """Extension point for connector mapping knowledge (future connector engine)."""

    artifact_type: ArtifactType = ArtifactType.CONNECTOR
    iib_connector_type: str = ""
    mule_connector: str = ""
    config_element: str = ""


class RuntimeKnowledgeEntry(KnowledgeEntry):
    """Extension point for runtime/transaction behaviour knowledge."""

    artifact_type: ArtifactType = ArtifactType.RUNTIME
    runtime_feature: str = ""
    mule_feature: str = ""


class BARKnowledgeEntry(KnowledgeEntry):
    """Extension point for BAR archive deployment knowledge (future BAR engine)."""

    artifact_type: ArtifactType = ArtifactType.BAR
    bar_artifact_type: str = ""
    extraction_rules: list[str] = Field(default_factory=list)
