"""Enriched message tree reference models."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from migration.iib.knowledge.models.message_tree import TreeOperationKind


class EnrichedTreeReference(BaseModel):
    esql_path: str
    tree_name: str
    domain: str | None = None
    field_path: str | None = None
    access: str
    operation_kind: str
    purpose: str = ""
    mule_equivalent: str = ""
    mule_expression: str = ""
    output_mime_type: str | None = None
    payload_effect: bool = False
    transport_effect: bool = False
    scope: str = "message"
    lifetime: str = "message"
    confidence: float = 0.85
    validation_issues: list[str] = Field(default_factory=list)
    knowledge_ref: str = ""

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()


class MessageTreeOperationSummary(BaseModel):
    payload_reads: list[str] = Field(default_factory=list)
    payload_writes: list[str] = Field(default_factory=list)
    variable_reads: list[str] = Field(default_factory=list)
    variable_writes: list[str] = Field(default_factory=list)
    header_reads: list[str] = Field(default_factory=list)
    header_writes: list[str] = Field(default_factory=list)
    metadata_reads: list[str] = Field(default_factory=list)
    metadata_writes: list[str] = Field(default_factory=list)
    error_references: list[str] = Field(default_factory=list)
    output_mime_types: list[str] = Field(default_factory=list)
    operation_kinds: list[str] = Field(default_factory=list)
    validation_issues: list[str] = Field(default_factory=list)
    has_transport_effect: bool = False
    has_payload_effect: bool = False

    def absorb(self, ref: EnrichedTreeReference) -> None:
        kind = ref.operation_kind
        if kind not in self.operation_kinds:
            self.operation_kinds.append(kind)
        if ref.output_mime_type and ref.output_mime_type not in self.output_mime_types:
            self.output_mime_types.append(ref.output_mime_type)
        self.validation_issues.extend(issue for issue in ref.validation_issues if issue not in self.validation_issues)
        if ref.payload_effect:
            self.has_payload_effect = True
        if ref.transport_effect:
            self.has_transport_effect = True

        bucket_map = {
            TreeOperationKind.PAYLOAD_READ.value: self.payload_reads,
            TreeOperationKind.PAYLOAD_WRITE.value: self.payload_writes,
            TreeOperationKind.VARIABLE_READ.value: self.variable_reads,
            TreeOperationKind.VARIABLE_WRITE.value: self.variable_writes,
            TreeOperationKind.CONTEXT_VARIABLE_READ.value: self.variable_reads,
            TreeOperationKind.CONTEXT_VARIABLE_WRITE.value: self.variable_writes,
            TreeOperationKind.HEADER_READ.value: self.header_reads,
            TreeOperationKind.HEADER_WRITE.value: self.header_writes,
            TreeOperationKind.TRANSPORT_METADATA_READ.value: self.metadata_reads,
            TreeOperationKind.TRANSPORT_METADATA_WRITE.value: self.metadata_writes,
            TreeOperationKind.MESSAGE_PROPERTY_READ.value: self.metadata_reads,
            TreeOperationKind.MESSAGE_PROPERTY_WRITE.value: self.metadata_writes,
            TreeOperationKind.ERROR_INFORMATION.value: self.error_references,
        }
        target = bucket_map.get(kind)
        if target is not None and ref.esql_path not in target:
            target.append(ref.esql_path)
