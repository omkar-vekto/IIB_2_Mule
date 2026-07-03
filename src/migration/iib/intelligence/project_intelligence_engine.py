"""Enterprise Project Intelligence Engine orchestrator."""
from __future__ import annotations

from migration.iib.intelligence.artifact_inventory import ArtifactInventoryBuilder
from migration.iib.intelligence.dependency_graph import DependencyGraphBuilder
from migration.iib.intelligence.migration_planner import ProjectMigrationPlanner
from migration.iib.intelligence.plan_context_enricher import enrich_conversion_plans_with_project_context
from migration.iib.intelligence.project_graph_models import ProjectGraph, ProjectMigrationPlan
from migration.iib.intelligence.project_validator import ProjectGraphValidator
from migration.iib.intelligence.risk_analyzer import ProjectRiskAnalyzer
from migration.iib.intelligence.shared_asset_analyzer import SharedAssetAnalyzer
from migration.iib.ir.iib_ir_models import MigrationProject


class ProjectIntelligenceEngine:
    """Build project-wide graph intelligence from existing MigrationProject IR."""

    def __init__(self, knowledge: dict | None = None) -> None:
        if knowledge is None:
            from migration.iib.knowledge.loader import KnowledgeLoader

            knowledge = KnowledgeLoader().project_intelligence_raw
        self._knowledge = knowledge

    def build(self, project: MigrationProject) -> MigrationProject:
        inventory = ArtifactInventoryBuilder(self._knowledge).build(project)
        dependencies, transport_links = DependencyGraphBuilder().build(project, inventory)
        shared_assets = SharedAssetAnalyzer(self._knowledge).analyze(inventory, dependencies)
        graph = ProjectGraph(
            project_name=project.name,
            project_path=project.project_path,
            artifacts=inventory,
            dependencies=dependencies,
            transport_links=transport_links,
            shared_assets=shared_assets,
            external_systems=[
                item for item in inventory if item.kind in {"queue", "http_endpoint", "database", "wsdl"}
            ],
            metadata={"source_file_count": len(project.source_files)},
        )
        validation_issues = ProjectGraphValidator().validate(graph)
        risks = ProjectRiskAnalyzer(self._knowledge).analyze(graph)
        migration_plan = ProjectMigrationPlanner().plan(graph, risks, validation_issues)

        project.project_graph = graph
        project.project_migration_plan = migration_plan
        project.metadata["project_intelligence"] = {
            "artifact_count": len(graph.artifacts),
            "dependency_count": len(graph.dependencies),
            "shared_asset_count": len(shared_assets),
            "risk_count": len(risks),
            "validation_issue_count": len(validation_issues),
            "confidence": migration_plan.confidence,
        }
        return project


def build_project_intelligence(project: MigrationProject) -> MigrationProject:
    """Entry point used by IR builder and tests."""
    return ProjectIntelligenceEngine().build(project)
