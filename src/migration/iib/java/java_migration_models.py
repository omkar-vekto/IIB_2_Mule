"""Java migration analysis models."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from migration.iib.knowledge.models.java_knowledge import JavaMigrationStrategy


class JavaApiUsage(BaseModel):
    api_name: str
    package: str = ""
    import_path: str = ""
    usage_kind: str = "reference"
    migration_strategy: str = JavaMigrationStrategy.MANUAL_MIGRATION.value
    mule_equivalent: str = ""
    replacement_class: str = ""
    confidence: float = 0.75
    reason: str = ""
    evidence: str = ""
    knowledge_ref: str = ""
    automatic_migration_supported: bool = False


class JavaImportInfo(BaseModel):
    import_path: str
    category: str = "standard"
    migration_strategy: str = JavaMigrationStrategy.MANUAL_MIGRATION.value
    knowledge_ref: str = ""
    deprecated: bool = False
    unsupported: bool = False


class JavaImportAnalysis(BaseModel):
    imports: list[JavaImportInfo] = Field(default_factory=list)
    ibm_packages: list[str] = Field(default_factory=list)
    third_party_packages: list[str] = Field(default_factory=list)
    standard_packages: list[str] = Field(default_factory=list)
    unsupported_imports: list[str] = Field(default_factory=list)


class JavaMigrationDecision(BaseModel):
    scope: str
    name: str
    strategy: str
    confidence: float
    reason: str
    evidence: str = ""
    mule_equivalent: str = ""
    requires_manual_review: bool = False


class HelperClassPlan(BaseModel):
    class_name: str
    package: str
    source_class: str = ""
    required_imports: list[str] = Field(default_factory=list)
    methods: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    wrapper_methods: list[dict[str, Any]] = Field(default_factory=list)
    mule_invocation: dict[str, Any] = Field(default_factory=dict)
    manual_review_required: bool = True
    reason: str = ""
    confidence: float = 0.75


class DependencyRecommendation(BaseModel):
    dependency_key: str
    group_id: str = ""
    artifact_id: str = ""
    reason: str = ""
    required: bool = True
    manual_replacement: bool = False


class JavaMigrationAnalysis(BaseModel):
    source_file: str = ""
    class_name: str = ""
    package: str | None = None
    java_class_fqcn: str = ""
    methods: list[str] = Field(default_factory=list)
    api_usages: list[JavaApiUsage] = Field(default_factory=list)
    import_analysis: JavaImportAnalysis = Field(default_factory=JavaImportAnalysis)
    decisions: list[JavaMigrationDecision] = Field(default_factory=list)
    helper_plans: list[HelperClassPlan] = Field(default_factory=list)
    dependencies: list[DependencyRecommendation] = Field(default_factory=list)
    features: list[str] = Field(default_factory=list)
    validation_issues: list[str] = Field(default_factory=list)
    overall_strategy: str = JavaMigrationStrategy.MANUAL_MIGRATION.value
    confidence: float = 0.75
    requires_manual_review: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)
