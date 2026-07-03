"""Message tree knowledge model for IBM ACE/IIB runtime semantics."""
from __future__ import annotations

from enum import Enum

from pydantic import Field

from migration.iib.knowledge.models.base import (
    ArtifactType,
    ConfidenceRule,
    KnowledgeEntry,
    ManualReviewCondition,
)


class TreeScope(str, Enum):
    MESSAGE = "message"
    FLOW = "flow"
    NODE = "node"
    SHARED = "shared"
    ERROR = "error"


class TreeMutability(str, Enum):
    READ_ONLY = "read_only"
    READ_WRITE = "read_write"
    WRITE_ONLY = "write_only"


class TreeOperationKind(str, Enum):
    PAYLOAD_READ = "payload_read"
    PAYLOAD_WRITE = "payload_write"
    VARIABLE_READ = "variable_read"
    VARIABLE_WRITE = "variable_write"
    TRANSPORT_METADATA_READ = "transport_metadata_read"
    TRANSPORT_METADATA_WRITE = "transport_metadata_write"
    HEADER_READ = "header_read"
    HEADER_WRITE = "header_write"
    MESSAGE_PROPERTY_READ = "message_property_read"
    MESSAGE_PROPERTY_WRITE = "message_property_write"
    DESTINATION_OVERRIDE = "destination_override"
    ERROR_INFORMATION = "error_information"
    CONTEXT_VARIABLE_READ = "context_variable_read"
    CONTEXT_VARIABLE_WRITE = "context_variable_write"
    UNKNOWN = "unknown"


class MessageTreeKnowledgeEntry(KnowledgeEntry):
    """Runtime semantics for an IBM message tree root or domain."""

    artifact_type: ArtifactType = ArtifactType.MESSAGE_TREE
    tree_name: str
    domain: str | None = None
    purpose: str = ""
    runtime_behaviour: str = ""
    read_semantics: str = ""
    write_semantics: str = ""
    scope: TreeScope = TreeScope.MESSAGE
    lifetime: str = "message"
    mutability: TreeMutability = TreeMutability.READ_WRITE
    transport_effects: list[str] = Field(default_factory=list)
    payload_effects: list[str] = Field(default_factory=list)
    mule_equivalent: str = ""
    mule_expression_template: str = ""
    output_mime_type: str | None = None
    validation_rules: list[str] = Field(default_factory=list)
    confidence_rules: list[ConfidenceRule] = Field(default_factory=list)
    manual_review_rules: list[ManualReviewCondition] = Field(default_factory=list)
    lookup_aliases: list[str] = Field(default_factory=list)
    supported: bool = True

    @property
    def lookup_key(self) -> str:
        if self.domain:
            return f"{self.tree_name}.{self.domain}"
        return self.tree_name

    def classify_access(self, access: str) -> TreeOperationKind:
        access_lower = access.lower()
        is_read = access_lower == "read"
        is_write = access_lower == "write"

        if self.tree_name == "ExceptionList":
            return TreeOperationKind.ERROR_INFORMATION
        if self.tree_name == "Properties":
            if is_read:
                return TreeOperationKind.MESSAGE_PROPERTY_READ
            return TreeOperationKind.MESSAGE_PROPERTY_WRITE
        if self.tree_name in {"MQMD", "RFH2"}:
            if is_read:
                return TreeOperationKind.TRANSPORT_METADATA_READ
            return TreeOperationKind.TRANSPORT_METADATA_WRITE
        if self.tree_name in {"HTTPInputHeader", "HTTPResponseHeader"}:
            if is_read:
                return TreeOperationKind.HEADER_READ
            return TreeOperationKind.HEADER_WRITE
        if self.domain in {"MQMD", "RFH2"}:
            if is_read:
                return TreeOperationKind.TRANSPORT_METADATA_READ
            return TreeOperationKind.TRANSPORT_METADATA_WRITE
        if self.domain in {"HTTPInputHeader", "HTTPResponseHeader"}:
            if is_read:
                return TreeOperationKind.HEADER_READ
            return TreeOperationKind.HEADER_WRITE
        if self.tree_name in {"Environment", "LocalEnvironment", "InputLocalEnvironment", "Shared"}:
            if is_read:
                return (
                    TreeOperationKind.CONTEXT_VARIABLE_READ
                    if self.tree_name == "Shared"
                    else TreeOperationKind.VARIABLE_READ
                )
            return (
                TreeOperationKind.CONTEXT_VARIABLE_WRITE
                if self.tree_name == "Shared"
                else TreeOperationKind.VARIABLE_WRITE
            )
        if self.tree_name == "InputRoot":
            if self.domain:
                return TreeOperationKind.PAYLOAD_READ if is_read else TreeOperationKind.PAYLOAD_WRITE
            return TreeOperationKind.PAYLOAD_READ if is_read else TreeOperationKind.UNKNOWN
        if self.tree_name == "OutputRoot":
            if self.domain:
                return TreeOperationKind.PAYLOAD_WRITE if is_write else TreeOperationKind.PAYLOAD_READ
            return TreeOperationKind.PAYLOAD_WRITE if is_write else TreeOperationKind.UNKNOWN
        return TreeOperationKind.UNKNOWN

    def has_payload_effect(self, access: str) -> bool:
        kind = self.classify_access(access)
        return kind in {TreeOperationKind.PAYLOAD_READ, TreeOperationKind.PAYLOAD_WRITE}

    def has_transport_effect(self, access: str) -> bool:
        kind = self.classify_access(access)
        return kind in {
            TreeOperationKind.TRANSPORT_METADATA_READ,
            TreeOperationKind.TRANSPORT_METADATA_WRITE,
            TreeOperationKind.HEADER_READ,
            TreeOperationKind.HEADER_WRITE,
            TreeOperationKind.DESTINATION_OVERRIDE,
        } or bool(self.transport_effects)
