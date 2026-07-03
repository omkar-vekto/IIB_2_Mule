"""Project graph and migration planning models."""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ArtifactKind(str, Enum):
    APPLICATION = "application"
    FLOW = "flow"
    SUBFLOW = "subflow"
    NODE = "node"
    ESQL = "esql"
    MAP = "map"
    JAVA = "java"
    XSD = "xsd"
    WSDL = "wsdl"
    BAR = "bar"
    PROPERTIES = "properties"
    POLICY = "policy"
    QUEUE = "queue"
    HTTP_ENDPOINT = "http_endpoint"
    DATABASE = "database"
    CONNECTOR = "connector"
    LIBRARY = "library"


class ArtifactRef(BaseModel):
    artifact_id: str
    kind: str
    name: str
    source_file: str | None = None
    owner_flow: str | None = None
    owner_node: str | None = None
    supported: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class DependencyEdge(BaseModel):
    source_id: str
    target_id: str
    dependency_type: str
    evidence: str = ""
    transitive: bool = False


class TransportLink(BaseModel):
    link_id: str
    kind: str
    name: str
    producers: list[str] = Field(default_factory=list)
    consumers: list[str] = Field(default_factory=list)
    status: str = "review"


class SharedAsset(BaseModel):
    asset_id: str
    kind: str
    name: str
    used_by: list[str] = Field(default_factory=list)
    reuse_count: int = 0
    mule_recommendation: str = ""


class RiskItem(BaseModel):
    risk_id: str
    category: str
    severity: str
    message: str
    artifact_refs: list[str] = Field(default_factory=list)
    remediation: str = ""


class MigrationPhase(BaseModel):
    phase_id: str
    name: str
    artifact_ids: list[str] = Field(default_factory=list)
    parallelizable: bool = True
    blocked_by: list[str] = Field(default_factory=list)


class ProjectMigrationPlan(BaseModel):
    plan_id: str
    migration_order: list[str] = Field(default_factory=list)
    phases: list[MigrationPhase] = Field(default_factory=list)
    shared_assets: list[SharedAsset] = Field(default_factory=list)
    critical_assets: list[str] = Field(default_factory=list)
    reusable_modules: list[str] = Field(default_factory=list)
    api_boundaries: list[str] = Field(default_factory=list)
    library_extraction_opportunities: list[str] = Field(default_factory=list)
    risks: list[RiskItem] = Field(default_factory=list)
    validation_issues: list[str] = Field(default_factory=list)
    confidence: float = 0.75
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProjectGraph(BaseModel):
    project_name: str
    project_path: str
    artifacts: list[ArtifactRef] = Field(default_factory=list)
    dependencies: list[DependencyEdge] = Field(default_factory=list)
    transport_links: list[TransportLink] = Field(default_factory=list)
    shared_assets: list[SharedAsset] = Field(default_factory=list)
    external_systems: list[ArtifactRef] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    def artifact(self, artifact_id: str) -> ArtifactRef | None:
        for item in self.artifacts:
            if item.artifact_id == artifact_id:
                return item
        return None

    def dependents(self, artifact_id: str) -> list[str]:
        return [edge.source_id for edge in self.dependencies if edge.target_id == artifact_id]

    def dependencies_of(self, artifact_id: str) -> list[str]:
        return [edge.target_id for edge in self.dependencies if edge.source_id == artifact_id]
