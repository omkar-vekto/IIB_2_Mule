"""Conversion plan model produced by future migration engines."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from migration.iib.knowledge.models.base import ArtifactType


class PlannedProcessor(BaseModel):
    processor_type: str
    name: str = ""
    config_ref: str | None = None
    source_operation_ids: list[str] = Field(default_factory=list)
    classifications: list[str] = Field(default_factory=list)
    confidence: float = 1.0
    reason: str = ""
    evidence: str = ""
    xml_fragment: str | None = None
    dwl_files: dict[str, str] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class PlannedGlobalConfig(BaseModel):
    config_type: str
    config_ref: str
    connector: str = ""
    properties: dict[str, Any] = Field(default_factory=dict)
    xml_fragment: str | None = None
    dedupe_key: str = ""


class PlannedDependency(BaseModel):
    group_id: str
    artifact_id: str
    version: str
    classifier: str = "mule-plugin"
    scope: str = "compile"
    dedupe_key: str = ""
    reason: str = ""


class PlannedNamespace(BaseModel):
    prefix: str
    namespace_url: str
    schema_location: str = ""


class ValidationTask(BaseModel):
    task_id: str
    scope: str
    rule: str
    severity: str = "warning"
    message: str = ""
    artifact_ref: str = ""


class ConversionWarning(BaseModel):
    code: str
    message: str
    severity: str = "warning"
    artifact_ref: str = ""
    remediation: str = ""


class ManualAction(BaseModel):
    action_id: str
    title: str
    description: str
    priority: str = "medium"
    artifact_ref: str = ""


class ReviewItem(BaseModel):
    item_id: str
    title: str
    reason: str
    confidence: float
    artifact_ref: str = ""
    evidence: str = ""


class ConversionPlan(BaseModel):
    """Structured output every future conversion engine should produce."""

    plan_id: str
    source_artifact_id: str
    source_artifact_type: ArtifactType
    processors: list[PlannedProcessor] = Field(default_factory=list)
    global_configurations: list[PlannedGlobalConfig] = Field(default_factory=list)
    dependencies: list[PlannedDependency] = Field(default_factory=list)
    namespaces: list[PlannedNamespace] = Field(default_factory=list)
    validation_tasks: list[ValidationTask] = Field(default_factory=list)
    warnings: list[ConversionWarning] = Field(default_factory=list)
    confidence: float = 1.0
    manual_actions: list[ManualAction] = Field(default_factory=list)
    review_items: list[ReviewItem] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    def add_warning(self, code: str, message: str, *, severity: str = "warning", artifact_ref: str = "") -> None:
        self.warnings.append(
            ConversionWarning(code=code, message=message, severity=severity, artifact_ref=artifact_ref)
        )

    def add_review_item(
        self,
        item_id: str,
        title: str,
        reason: str,
        confidence: float,
        *,
        artifact_ref: str = "",
        evidence: str = "",
    ) -> None:
        self.review_items.append(
            ReviewItem(
                item_id=item_id,
                title=title,
                reason=reason,
                confidence=confidence,
                artifact_ref=artifact_ref,
                evidence=evidence,
            )
        )

    @classmethod
    def empty(cls, artifact_id: str, artifact_type: ArtifactType, plan_id: str | None = None) -> "ConversionPlan":
        return cls(
            plan_id=plan_id or f"{artifact_type.value}:{artifact_id}",
            source_artifact_id=artifact_id,
            source_artifact_type=artifact_type,
        )

    def add_processor(self, processor: PlannedProcessor) -> None:
        self.processors.append(processor)

    def add_global_configuration(self, config: PlannedGlobalConfig) -> None:
        key = config.dedupe_key or config.config_ref
        if not any((item.dedupe_key or item.config_ref) == key for item in self.global_configurations):
            self.global_configurations.append(config)

    def add_dependency(self, dependency: PlannedDependency) -> None:
        key = dependency.dedupe_key or dependency.artifact_id
        if not any((item.dedupe_key or item.artifact_id) == key for item in self.dependencies):
            self.dependencies.append(dependency)

    def add_namespace(self, namespace: PlannedNamespace) -> None:
        if not any(item.prefix == namespace.prefix for item in self.namespaces):
            self.namespaces.append(namespace)

    def add_validation_task(self, task: ValidationTask) -> None:
        if not any(item.task_id == task.task_id for item in self.validation_tasks):
            self.validation_tasks.append(task)

    def add_manual_action(self, action: ManualAction) -> None:
        if not any(item.action_id == action.action_id for item in self.manual_actions):
            self.manual_actions.append(action)
