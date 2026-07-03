"""Project risk analysis."""
from __future__ import annotations

from migration.iib.intelligence.project_graph_models import (
    ArtifactKind,
    ArtifactRef,
    DependencyEdge,
    ProjectGraph,
    RiskItem,
    TransportLink,
)


class ProjectRiskAnalyzer:
    def __init__(self, knowledge: dict | None = None) -> None:
        self._rules = (knowledge or {}).get("risk_rules", {})

    def analyze(self, graph: ProjectGraph) -> list[RiskItem]:
        risks: list[RiskItem] = []
        risks.extend(self._dead_artifacts(graph))
        risks.extend(self._unsupported_artifacts(graph))
        risks.extend(self._orphan_transport(graph.transport_links))
        risks.extend(self._circular_dependencies(graph.dependencies))
        risks.extend(self._high_risk_java(graph.artifacts))
        risks.extend(self._duplicate_assets(graph.artifacts))
        return risks

    def _dead_artifacts(self, graph: ProjectGraph) -> list[RiskItem]:
        referenced = {edge.target_id for edge in graph.dependencies}
        referenced.update(edge.source_id for edge in graph.dependencies)
        dead_kinds = {ArtifactKind.ESQL.value, ArtifactKind.JAVA.value, ArtifactKind.XSD.value, ArtifactKind.MAP.value}
        risks: list[RiskItem] = []
        for item in graph.artifacts:
            if item.kind not in dead_kinds:
                continue
            if item.artifact_id not in referenced:
                risks.append(
                    RiskItem(
                        risk_id=f"dead:{item.artifact_id}",
                        category="dead_artifact",
                        severity=self._rules.get("dead_artifact", {}).get("severity", "warning"),
                        message=f"Unused {item.kind} '{item.name}'",
                        artifact_refs=[item.artifact_id],
                        remediation="Remove or wire into a flow before migration",
                    )
                )
        return risks

    def _unsupported_artifacts(self, graph: ProjectGraph) -> list[RiskItem]:
        return [
            RiskItem(
                risk_id=f"unsupported:{item.artifact_id}",
                category="unsupported_artifact",
                severity=self._rules.get("unsupported_artifact", {}).get("severity", "warning"),
                message=f"Unsupported artifact '{item.name}' ({item.kind})",
                artifact_refs=[item.artifact_id],
            )
            for item in graph.artifacts
            if not item.supported
        ]

    def _orphan_transport(self, links: list[TransportLink]) -> list[RiskItem]:
        return [
            RiskItem(
                risk_id=f"orphan:{link.link_id}",
                category="orphan_transport",
                severity=self._rules.get("orphan_transport", {}).get("severity", "warning"),
                message=f"Transport {link.kind} '{link.name}' is not fully linked ({link.status})",
                artifact_refs=[link.link_id],
            )
            for link in links
            if link.status != "linked"
        ]

    def _circular_dependencies(self, dependencies: list[DependencyEdge]) -> list[RiskItem]:
        graph: dict[str, set[str]] = {}
        for edge in dependencies:
            if edge.transitive:
                continue
            graph.setdefault(edge.source_id, set()).add(edge.target_id)
        cycles: list[list[str]] = []
        visited: set[str] = set()
        stack: set[str] = set()

        def dfs(node: str, path: list[str]) -> None:
            if node in stack:
                if node in path:
                    start = path.index(node)
                    cycles.append(path[start:] + [node])
                return
            if node in visited:
                return
            visited.add(node)
            stack.add(node)
            for nxt in graph.get(node, set()):
                dfs(nxt, path + [nxt])
            stack.remove(node)

        for node in graph:
            dfs(node, [node])

        return [
            RiskItem(
                risk_id=f"cycle:{index}",
                category="circular_dependency",
                severity=self._rules.get("circular_dependency", {}).get("severity", "error"),
                message=f"Circular dependency: {' -> '.join(cycle)}",
                artifact_refs=cycle,
            )
            for index, cycle in enumerate(cycles)
        ]

    def _high_risk_java(self, artifacts: list[ArtifactRef]) -> list[RiskItem]:
        return [
            RiskItem(
                risk_id=f"java:{item.artifact_id}",
                category="high_risk_java",
                severity=self._rules.get("high_risk_java", {}).get("severity", "warning"),
                message=f"Java class '{item.name}' uses IBM broker APIs",
                artifact_refs=[item.artifact_id],
                remediation="Run Java Migration Engine and plan helper wrappers",
            )
            for item in artifacts
            if item.kind == ArtifactKind.JAVA.value and item.metadata.get("uses_mb_api")
        ]

    def _duplicate_assets(self, artifacts: list[ArtifactRef]) -> list[RiskItem]:
        seen: dict[tuple[str, str], str] = {}
        risks: list[RiskItem] = []
        for item in artifacts:
            key = (item.kind, item.name)
            if key in seen:
                risks.append(
                    RiskItem(
                        risk_id=f"duplicate:{item.artifact_id}",
                        category="duplicate_asset",
                        severity=self._rules.get("duplicate_asset", {}).get("severity", "warning"),
                        message=f"Duplicate {item.kind} '{item.name}'",
                        artifact_refs=[seen[key], item.artifact_id],
                    )
                )
            else:
                seen[key] = item.artifact_id
        return risks
