"""Schema and API knowledge entry models."""
from __future__ import annotations

from typing import Any

from pydantic import Field

from migration.iib.knowledge.models.base import ArtifactType, KnowledgeEntry


class XSDKnowledgeEntry(KnowledgeEntry):
    """XSD schema translation knowledge."""

    artifact_type: ArtifactType = ArtifactType.XSD
    schema_type: str = ""
    raml_equivalent: str = ""
    raml_strategy: str = ""
    type_mapping: dict[str, str] = Field(default_factory=dict)
    unsupported_features: list[str] = Field(default_factory=list)


class WSDLKnowledgeEntry(KnowledgeEntry):
    """WSDL/SOAP service migration knowledge."""

    artifact_type: ArtifactType = ArtifactType.WSDL
    service_pattern: str = ""
    mule_connector: str = ""
    config_element: str = ""
    processor: str = ""
    binding_style: str = ""
    fault_strategy: str = ""


class DfdlMrmKnowledgeEntry(KnowledgeEntry):
    """DFDL/MRM format migration knowledge."""

    artifact_type: ArtifactType = ArtifactType.MESSAGE_TREE
    format_type: str = ""
    migration_status: str = "manual_review"
    mule_equivalent: str = ""
    recommendation: str = ""
    supported_features: list[str] = Field(default_factory=list)
    unsupported_features: list[str] = Field(default_factory=list)
