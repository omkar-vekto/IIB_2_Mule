"""Build structured migration reports from verification results."""
from __future__ import annotations

import datetime
import uuid

from migration.iib.ir.iib_ir_models import MigrationProject
from migration.iib.verification.verification_models import (
    ArtifactReview,
    ConfidenceBreakdown,
    CoverageSummary,
    FlowReview,
    ManualReviewItem,
    MigrationReport,
)


class MigrationReportBuilder:
    def build(
        self,
        project: MigrationProject,
        *,
        flow_reviews: list[FlowReview],
        artifact_reviews: list[ArtifactReview],
        coverage: list[CoverageSummary],
        warnings: list[str],
        validation_failures: list[str],
        manual_actions: list[ManualReviewItem],
        confidence: ConfidenceBreakdown,
    ) -> MigrationReport:
        inventory = {
            "flows": len(project.flows),
            "subflows": len(project.subflows),
            "nodes": sum(len(f.nodes) for f in [*project.flows, *project.subflows]),
            "esql_modules": sum(len(t.esql_modules) for t in project.transformations),
            "schemas": len(project.schemas),
            "services": len(project.services),
            "java_assets": len(project.java_assets),
            "connectors": len(project.connectors),
            "source_files": len(project.source_files),
        }

        unsupported = [a for a in artifact_reviews if a.status in {"unsupported", "manual"}]
        phases: list[str] = []
        shared: list[str] = []
        risks: list[str] = []
        if project.project_migration_plan:
            phases = [p.name for p in project.project_migration_plan.phases]
            shared = [s.name for s in project.project_migration_plan.shared_assets]
            risks = [r.message for r in project.project_migration_plan.risks]

        node_cov = next((c for c in coverage if c.category == "nodes"), None)
        automation = node_cov.percentage if node_cov else 0.0

        return MigrationReport(
            report_id=str(uuid.uuid4()),
            project_name=project.name,
            generated_at=datetime.datetime.now().isoformat(timespec="seconds"),
            inventory=inventory,
            coverage=coverage,
            unsupported_artifacts=unsupported,
            warnings=warnings,
            validation_failures=validation_failures,
            manual_actions=manual_actions,
            confidence=confidence,
            migration_phases=phases,
            shared_assets=shared,
            project_risks=risks,
            flow_reviews=flow_reviews,
            artifact_reviews=artifact_reviews,
            metadata={
                "automation_percentage": automation,
                "project_intelligence": project.metadata.get("project_intelligence", {}),
                "schema_migration_confidence": project.metadata.get("schema_migration", {}).get("confidence"),
            },
        )
