"""Identify shared assets across the project graph."""
from __future__ import annotations

from collections import defaultdict

from migration.iib.intelligence.project_graph_models import ArtifactKind, ArtifactRef, DependencyEdge, SharedAsset


class SharedAssetAnalyzer:
    def __init__(self, knowledge: dict | None = None) -> None:
        self._recommendations = (knowledge or {}).get("mule_reuse_recommendations", {})

    def analyze(self, artifacts: list[ArtifactRef], dependencies: list[DependencyEdge]) -> list[SharedAsset]:
        usage: dict[str, list[str]] = defaultdict(list)
        names: dict[str, ArtifactRef] = {}
        for edge in dependencies:
            if edge.dependency_type in {"uses_esql", "uses_java", "uses_queue", "schema_reference", "calls_subflow"}:
                usage[edge.target_id].append(edge.source_id)
                if edge.target_id not in names:
                    for item in artifacts:
                        if item.artifact_id == edge.target_id:
                            names[edge.target_id] = item
                            break
        shared: list[SharedAsset] = []
        for asset_id, users in usage.items():
            if len(users) < 2:
                continue
            item = names.get(asset_id)
            if not item:
                continue
            rec_key = {
                ArtifactKind.ESQL.value: "shared_esql",
                ArtifactKind.MAP.value: "shared_esql",
                ArtifactKind.JAVA.value: "shared_java",
                ArtifactKind.XSD.value: "shared_schema",
                ArtifactKind.WSDL.value: "shared_wsdl",
                ArtifactKind.QUEUE.value: "shared_queue",
                ArtifactKind.SUBFLOW.value: "shared_subflow",
            }.get(item.kind, "shared_esql")
            shared.append(
                SharedAsset(
                    asset_id=asset_id,
                    kind=item.kind,
                    name=item.name,
                    used_by=sorted(set(users)),
                    reuse_count=len(set(users)),
                    mule_recommendation=self._recommendations.get(rec_key, "Extract to reusable Mule module"),
                )
            )
        return sorted(shared, key=lambda item: (-item.reuse_count, item.name))
