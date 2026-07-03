"""Enterprise Reviewer & Verification Engine orchestrator."""
from __future__ import annotations

import datetime

from migration.iib.ir.iib_ir_models import MigrationProject
from migration.iib.verification.artifact_reviewers import ArtifactReviewers
from migration.iib.verification.confidence_engine import ConfidenceEngine
from migration.iib.verification.coverage_analyzer import CoverageAnalyzer
from migration.iib.verification.migration_report_builder import MigrationReportBuilder
from migration.iib.verification.project_dashboard import ProjectDashboardBuilder
from migration.iib.verification.validation_aggregator import ValidationAggregator
from migration.iib.verification.verification_models import ProjectReview


class VerificationEngine:
    """Aggregate verification across source IR, ConversionPlans, and engine outputs."""

    def __init__(self) -> None:
        self._reviewers = ArtifactReviewers()
        self._coverage = CoverageAnalyzer()
        self._confidence = ConfidenceEngine()
        self._aggregator = ValidationAggregator()
        self._report_builder = MigrationReportBuilder()
        self._dashboard_builder = ProjectDashboardBuilder()

    def review(self, project: MigrationProject) -> ProjectReview:
        flow_reviews = self._reviewers.review_flows(project)
        node_reviews = self._reviewers.all_node_reviews(flow_reviews)
        artifact_reviews = self._reviewers.review_project_artifacts(project)
        coverage = self._coverage.analyze(project)
        warnings, failures, manual_actions = self._aggregator.collect_project_issues(project)
        project_confidence = self._confidence.project_confidence(project, node_reviews)

        migration_report = self._report_builder.build(
            project,
            flow_reviews=flow_reviews,
            artifact_reviews=artifact_reviews,
            coverage=coverage,
            warnings=warnings,
            validation_failures=failures,
            manual_actions=manual_actions,
            confidence=project_confidence,
        )

        dashboard = self._dashboard_builder.build(
            project,
            coverage=coverage,
            confidence=project_confidence,
            warnings=warnings,
            failures=failures,
        )

        return ProjectReview(
            project_name=project.name,
            project_path=project.project_path,
            migration_report=migration_report,
            dashboard=dashboard,
            flow_reviews=flow_reviews,
            artifact_reviews=artifact_reviews,
            evidence_index=self._reviewers.evidence_index,
        )


def build_verification_report(project: MigrationProject) -> ProjectReview:
    """Entry point — stores result on project.metadata and returns ProjectReview."""
    review = VerificationEngine().review(project)
    project.metadata["verification_report"] = review.to_json_dict()
    project.metadata["verification_summary"] = {
        "confidence": review.dashboard.confidence.score,
        "automation_percentage": review.dashboard.automation_percentage,
        "migration_blockers": review.dashboard.migration_blockers,
        "generated_at": review.migration_report.generated_at,
    }
    return review
