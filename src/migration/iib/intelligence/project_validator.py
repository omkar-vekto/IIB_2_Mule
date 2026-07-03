"""Validate project graph consistency."""
from __future__ import annotations

from migration.iib.intelligence.project_graph_models import ProjectGraph


class ProjectGraphValidator:
    def validate(self, graph: ProjectGraph) -> list[str]:
        issues: list[str] = []
        known = {item.artifact_id for item in graph.artifacts}
        for edge in graph.dependencies:
            if edge.source_id not in known and not edge.source_id.startswith("transport:"):
                issues.append(f"missing_reference:{edge.source_id}:error")
            if edge.target_id not in known:
                issues.append(f"missing_reference:{edge.target_id}:error")
        for link in graph.transport_links:
            if link.status != "linked":
                issues.append(f"orphan_transport:{link.link_id}:warning")
        if not graph.artifacts:
            issues.append("empty_inventory:error")
        return sorted(set(issues))
