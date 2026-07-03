"""Enterprise Reviewer & Verification models — JSON-serializable evidence-driven reports."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class Evidence(BaseModel):
    """Single traceability link in the migration chain."""

    evidence_id: str
    stage: str  # source | ir | semantic | plan | generated | validation
    artifact_ref: str = ""
    description: str = ""
    source_text: str = ""
    target_text: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class ManualReviewItem(BaseModel):
    item_id: str
    title: str
    reason: str
    priority: str = "medium"
    artifact_ref: str = ""
    evidence_ids: list[str] = Field(default_factory=list)


class ConfidenceBreakdown(BaseModel):
    score: float = 1.0
    reason: str = ""
    evidence_ids: list[str] = Field(default_factory=list)
    risk_factors: list[str] = Field(default_factory=list)
    manual_review_required: bool = False


class CoverageSummary(BaseModel):
    category: str
    total: int = 0
    covered: int = 0
    partial: int = 0
    manual: int = 0
    unsupported: int = 0
    percentage: float = 0.0

    def model_post_init(self, __context: Any) -> None:
        if self.total and self.percentage == 0.0:
            self.percentage = round((self.covered / self.total) * 100, 2)


class ArtifactReview(BaseModel):
    artifact_id: str
    artifact_kind: str
    name: str
    status: str = "review"  # verified | partial | manual | unsupported | skipped
    confidence: ConfidenceBreakdown = Field(default_factory=ConfidenceBreakdown)
    evidence: list[Evidence] = Field(default_factory=list)
    validation_issues: list[str] = Field(default_factory=list)
    manual_review_items: list[ManualReviewItem] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ComputeReview(ArtifactReview):
    esql_module: str = ""
    esql_routine: str = ""
    operation_count: int = 0
    classifications: list[str] = Field(default_factory=list)
    mixed_logic: bool = False


class JavaReview(ArtifactReview):
    java_class: str = ""
    strategy: str = ""
    api_usages: list[str] = Field(default_factory=list)


class SchemaReview(ArtifactReview):
    target_namespace: str = ""
    schema_type: str = ""  # xsd | wsdl | dfdl | mrm
    raml_artifacts: list[str] = Field(default_factory=list)


class NodeReview(BaseModel):
    node_id: str
    node_name: str
    node_kind: str
    flow_name: str = ""
    status: str = "review"
    confidence: ConfidenceBreakdown = Field(default_factory=ConfidenceBreakdown)
    evidence: list[Evidence] = Field(default_factory=list)
    processor_types: list[str] = Field(default_factory=list)
    validation_issues: list[str] = Field(default_factory=list)
    manual_review_items: list[ManualReviewItem] = Field(default_factory=list)
    compute_review: ComputeReview | None = None
    java_review: JavaReview | None = None
    schema_review: SchemaReview | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class FlowReview(BaseModel):
    flow_id: str
    flow_name: str
    flow_kind: str = "flow"  # flow | subflow
    node_reviews: list[NodeReview] = Field(default_factory=list)
    confidence: ConfidenceBreakdown = Field(default_factory=ConfidenceBreakdown)
    coverage: CoverageSummary = Field(default_factory=lambda: CoverageSummary(category="flow_nodes"))
    evidence: list[Evidence] = Field(default_factory=list)


class ProjectDashboard(BaseModel):
    project_name: str
    project_path: str = ""
    application_count: int = 1
    flow_count: int = 0
    subflow_count: int = 0
    artifact_count: int = 0
    coverage: list[CoverageSummary] = Field(default_factory=list)
    automation_percentage: float = 0.0
    confidence: ConfidenceBreakdown = Field(default_factory=ConfidenceBreakdown)
    estimated_manual_effort: str = "low"
    migration_blockers: list[str] = Field(default_factory=list)
    shared_assets: list[str] = Field(default_factory=list)
    high_risk_components: list[str] = Field(default_factory=list)
    migration_phases: list[str] = Field(default_factory=list)


class MigrationReport(BaseModel):
    report_id: str
    project_name: str
    generated_at: str = ""
    inventory: dict[str, int] = Field(default_factory=dict)
    coverage: list[CoverageSummary] = Field(default_factory=list)
    unsupported_artifacts: list[ArtifactReview] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    validation_failures: list[str] = Field(default_factory=list)
    manual_actions: list[ManualReviewItem] = Field(default_factory=list)
    confidence: ConfidenceBreakdown = Field(default_factory=ConfidenceBreakdown)
    migration_phases: list[str] = Field(default_factory=list)
    shared_assets: list[str] = Field(default_factory=list)
    project_risks: list[str] = Field(default_factory=list)
    flow_reviews: list[FlowReview] = Field(default_factory=list)
    artifact_reviews: list[ArtifactReview] = Field(default_factory=list)
    dashboard: ProjectDashboard | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    def to_json_dict(self) -> dict[str, Any]:
        return self.model_dump()


class ProjectReview(BaseModel):
    project_name: str
    project_path: str
    migration_report: MigrationReport
    dashboard: ProjectDashboard
    flow_reviews: list[FlowReview] = Field(default_factory=list)
    artifact_reviews: list[ArtifactReview] = Field(default_factory=list)
    evidence_index: dict[str, Evidence] = Field(default_factory=dict)

    def to_json_dict(self) -> dict[str, Any]:
        return self.model_dump()
