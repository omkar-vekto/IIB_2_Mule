"""Schema and API migration analysis models."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SchemaTypeInfo(BaseModel):
    name: str
    kind: str = "complex"  # complex | simple | element | group
    base_type: str | None = None
    extension_base: str | None = None
    restriction_base: str | None = None
    is_recursive: bool = False
    is_abstract: bool = False
    enumerations: list[str] = Field(default_factory=list)
    facets: dict[str, str] = Field(default_factory=dict)
    fields: list[dict[str, Any]] = Field(default_factory=list)
    container: str | None = None  # sequence | choice | all
    documentation: str = ""
    source_file: str = ""


class SchemaDocumentAnalysis(BaseModel):
    name: str
    source_file: str
    target_namespace: str = ""
    namespaces: dict[str, str] = Field(default_factory=dict)
    imports: list[dict[str, str]] = Field(default_factory=list)
    includes: list[dict[str, str]] = Field(default_factory=list)
    types: list[SchemaTypeInfo] = Field(default_factory=list)
    unresolved_imports: list[str] = Field(default_factory=list)
    circular_references: list[str] = Field(default_factory=list)
    shared: bool = False
    confidence: float = 0.9
    requires_manual_review: bool = False
    validation_issues: list[str] = Field(default_factory=list)


class WsdlOperationAnalysis(BaseModel):
    name: str
    input_message: str | None = None
    output_message: str | None = None
    soap_action: str | None = None
    faults: list[str] = Field(default_factory=list)
    headers: list[str] = Field(default_factory=list)
    input_type: str | None = None
    output_type: str | None = None


class WsdlServiceAnalysis(BaseModel):
    name: str
    source_file: str
    target_namespace: str = ""
    ports: list[str] = Field(default_factory=list)
    bindings: list[str] = Field(default_factory=list)
    schema_namespaces: list[str] = Field(default_factory=list)
    operations: list[WsdlOperationAnalysis] = Field(default_factory=list)
    linked_schema_files: list[str] = Field(default_factory=list)
    security_metadata: dict[str, Any] = Field(default_factory=dict)
    shared: bool = False
    confidence: float = 0.85
    requires_manual_review: bool = False
    validation_issues: list[str] = Field(default_factory=list)


class DfdlMrmClassification(BaseModel):
    format_type: str  # DFDL | MRM
    source_hint: str = ""
    migration_status: str = "manual_review"  # supported | partial | manual_review
    recommendation: str = ""
    mule_equivalent: str = ""
    confidence: float = 0.4
    requires_manual_review: bool = True


class SchemaMigrationResult(BaseModel):
    schema_analyses: list[SchemaDocumentAnalysis] = Field(default_factory=list)
    wsdl_analyses: list[WsdlServiceAnalysis] = Field(default_factory=list)
    dfdl_mrm: list[DfdlMrmClassification] = Field(default_factory=list)
    raml_artifacts: dict[str, str] = Field(default_factory=dict)
    schema_plans: dict[str, dict[str, Any]] = Field(default_factory=dict)
    wsdl_plans: dict[str, dict[str, Any]] = Field(default_factory=dict)
    validation_issues: list[str] = Field(default_factory=list)
    confidence: float = 0.85
    requires_manual_review: bool = False
