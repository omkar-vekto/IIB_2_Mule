from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from migration.iib.ir.iib_ir_models import MigrationProject, MigrationTask, ValidationErrorDetail


class MigrationState(BaseModel):
    project_path: str
    output_path: str
    source_files: list[str] = Field(default_factory=list)
    ir: MigrationProject
    migration_tasks: list[MigrationTask] = Field(default_factory=list)
    design: dict[str, object] = Field(default_factory=dict)
    generated_files: dict[str, str] = Field(default_factory=dict)
    errors: list[ValidationErrorDetail] = Field(default_factory=list)
    retry_count: int = 0
    max_retries: int = 3
    completed_tasks: list[str] = Field(default_factory=list)
    failed_tasks: list[str] = Field(default_factory=list)
    checkpoints: list[dict[str, object]] = Field(default_factory=list)
    metrics: dict[str, object] = Field(default_factory=dict)
    task_report: list[dict[str, object]] = Field(default_factory=list)
    status: str = "initialized"


def create_initial_state(project_path: Path, output_path: Path, ir: MigrationProject) -> MigrationState:
    return MigrationState(
        project_path=str(project_path.resolve()),
        output_path=str(output_path.resolve()),
        source_files=ir.source_files,
        ir=ir,
    )
