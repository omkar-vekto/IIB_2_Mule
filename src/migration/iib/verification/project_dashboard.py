"""Project-level dashboard summary model."""
from __future__ import annotations

from migration.iib.ir.iib_ir_models import MigrationProject
from migration.iib.verification.verification_models import ConfidenceBreakdown, CoverageSummary, ProjectDashboard


class ProjectDashboardBuilder:
    def build(
        self,
        project: MigrationProject,
        *,
        coverage: list[CoverageSummary],
        confidence: ConfidenceBreakdown,
        warnings: list[str],
        failures: list[str],
    ) -> ProjectDashboard:
        node_cov = next((c for c in coverage if c.category == "nodes"), None)
        automation = node_cov.percentage if node_cov else 0.0

        blockers = list(failures[:10])
        high_risk: list[str] = []
        shared: list[str] = []
        phases: list[str] = []

        if project.project_migration_plan:
            high_risk = [
                r.message for r in project.project_migration_plan.risks if r.severity in {"high", "critical"}
            ]
            shared = [s.name for s in project.project_migration_plan.shared_assets]
            phases = [p.name for p in project.project_migration_plan.phases]

        artifact_count = 0
        if project.project_graph:
            artifact_count = len(project.project_graph.artifacts)

        effort = "low"
        if confidence.manual_review_required or automation < 60:
            effort = "high"
        elif automation < 85 or warnings:
            effort = "medium"

        return ProjectDashboard(
            project_name=project.name,
            project_path=project.project_path,
            flow_count=len(project.flows),
            subflow_count=len(project.subflows),
            artifact_count=artifact_count,
            coverage=coverage,
            automation_percentage=automation,
            confidence=confidence,
            estimated_manual_effort=effort,
            migration_blockers=blockers,
            shared_assets=shared,
            high_risk_components=high_risk,
            migration_phases=phases,
        )
