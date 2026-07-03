"""Generate project-wide migration plan from graph intelligence."""
from __future__ import annotations

from migration.iib.intelligence.project_graph_models import (
    ArtifactKind,
    ArtifactRef,
    DependencyEdge,
    MigrationPhase,
    ProjectGraph,
    ProjectMigrationPlan,
    RiskItem,
    SharedAsset,
)


class ProjectMigrationPlanner:
    def plan(
        self,
        graph: ProjectGraph,
        risks: list[RiskItem],
        validation_issues: list[str],
    ) -> ProjectMigrationPlan:
        order = self._migration_order(graph)
        phases = self._phases(graph, order)
        critical = [item.asset_id for item in graph.shared_assets if item.reuse_count >= 3]
        reusable = [item.name for item in graph.shared_assets]
        api_boundaries = [
            item.name for item in graph.artifacts if item.kind in {ArtifactKind.WSDL.value, ArtifactKind.HTTP_ENDPOINT.value}
        ]
        library_ops = [
            item.name
            for item in graph.artifacts
            if item.kind == ArtifactKind.JAVA.value and item.metadata.get("uses_mb_api")
        ]
        confidence = 0.9
        if risks:
            confidence = min(confidence, min(0.85 if risk.severity != "error" else 0.6 for risk in risks))
        if validation_issues:
            confidence = min(confidence, 0.75)
        return ProjectMigrationPlan(
            plan_id=f"migration:{graph.project_name}",
            migration_order=order,
            phases=phases,
            shared_assets=graph.shared_assets,
            critical_assets=critical,
            reusable_modules=reusable,
            api_boundaries=api_boundaries,
            library_extraction_opportunities=library_ops,
            risks=risks,
            validation_issues=validation_issues,
            confidence=confidence,
            metadata={
                "artifact_count": len(graph.artifacts),
                "dependency_count": len(graph.dependencies),
                "transport_link_count": len(graph.transport_links),
            },
        )

    def _migration_order(self, graph: ProjectGraph) -> list[str]:
        indegree: dict[str, int] = {item.artifact_id: 0 for item in graph.artifacts}
        outgoing: dict[str, list[str]] = {item.artifact_id: [] for item in graph.artifacts}
        for edge in graph.dependencies:
            if edge.transitive or edge.dependency_type == "contains":
                continue
            if edge.target_id in indegree and edge.source_id in outgoing:
                outgoing[edge.source_id].append(edge.target_id)
                indegree[edge.target_id] += 1
        ready = [aid for aid, degree in indegree.items() if degree == 0]
        order: list[str] = []
        while ready:
            current = ready.pop(0)
            order.append(current)
            for target in outgoing.get(current, []):
                indegree[target] -= 1
                if indegree[target] == 0:
                    ready.append(target)
        remaining = [aid for aid in indegree if aid not in order]
        order.extend(remaining)
        return order

    def _phases(self, graph: ProjectGraph, order: list[str]) -> list[MigrationPhase]:
        phases: list[MigrationPhase] = []
        groups = {
            "foundation": [ArtifactKind.XSD.value, ArtifactKind.WSDL.value, ArtifactKind.PROPERTIES.value],
            "shared": [ArtifactKind.ESQL.value, ArtifactKind.JAVA.value, ArtifactKind.MAP.value],
            "flows": [ArtifactKind.FLOW.value, ArtifactKind.SUBFLOW.value],
            "runtime": [ArtifactKind.NODE.value, ArtifactKind.QUEUE.value, ArtifactKind.HTTP_ENDPOINT.value],
        }
        by_kind: dict[str, list[str]] = {key: [] for key in groups}
        artifact_kind = {item.artifact_id: item.kind for item in graph.artifacts}
        for artifact_id in order:
            kind = artifact_kind.get(artifact_id, "")
            for phase_name, kinds in groups.items():
                if kind in kinds:
                    by_kind[phase_name].append(artifact_id)
                    break
        blocked: list[str] = []
        for index, (phase_name, artifact_ids) in enumerate(by_kind.items()):
            if not artifact_ids:
                continue
            phases.append(
                MigrationPhase(
                    phase_id=f"phase_{index + 1}_{phase_name}",
                    name=phase_name.replace("_", " ").title(),
                    artifact_ids=artifact_ids,
                    parallelizable=phase_name in {"shared", "runtime"},
                    blocked_by=list(blocked),
                )
            )
            blocked.append(phases[-1].phase_id)
        return phases
