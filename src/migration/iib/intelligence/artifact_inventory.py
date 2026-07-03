"""Build artifact inventory from MigrationProject IR."""
from __future__ import annotations

import re
from pathlib import Path

from migration.iib.generators.esql_resolver import normalize_esql_name, parse_compute_expression
from migration.iib.intelligence.project_graph_models import ArtifactKind, ArtifactRef
from migration.iib.ir.iib_ir_models import MigrationProject, NodeKind


def _aid(kind: str, name: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", name)
    return f"{kind}:{safe}"


class ArtifactInventoryBuilder:
    """Index all project artifacts without re-parsing files."""

    def __init__(self, knowledge: dict | None = None) -> None:
        self._knowledge = knowledge or {}
        self._types = self._knowledge.get("artifact_types", {})

    def build(self, project: MigrationProject) -> list[ArtifactRef]:
        artifacts: list[ArtifactRef] = []
        artifacts.append(
            ArtifactRef(
                artifact_id=_aid(ArtifactKind.APPLICATION.value, project.name),
                kind=ArtifactKind.APPLICATION.value,
                name=project.name,
                source_file=project.project_path,
                metadata={"flow_count": len(project.flows), "subflow_count": len(project.subflows)},
            )
        )
        for flow in project.flows:
            flow_id = _aid(ArtifactKind.FLOW.value, flow.name)
            artifacts.append(
                ArtifactRef(
                    artifact_id=flow_id,
                    kind=ArtifactKind.FLOW.value,
                    name=flow.name,
                    source_file=flow.source_file,
                    supported=self._supported("msgflow"),
                    metadata={"node_count": len(flow.nodes)},
                )
            )
            for node in flow.nodes:
                node_id = _aid(ArtifactKind.NODE.value, f"{flow.name}.{node.name}")
                artifacts.append(
                    ArtifactRef(
                        artifact_id=node_id,
                        kind=ArtifactKind.NODE.value,
                        name=node.name,
                        source_file=flow.source_file,
                        owner_flow=flow.name,
                        owner_node=node.id or node.name,
                        metadata={"node_kind": node.kind.value, "configuration": dict(node.configuration or {})},
                    )
                )
        for subflow in project.subflows:
            artifacts.append(
                ArtifactRef(
                    artifact_id=_aid(ArtifactKind.SUBFLOW.value, subflow.name),
                    kind=ArtifactKind.SUBFLOW.value,
                    name=subflow.name,
                    source_file=subflow.source_file,
                    supported=self._supported("subflow"),
                    metadata={"node_count": len(subflow.nodes)},
                )
            )
        for transformation in project.transformations:
            suffix = Path(transformation.source_file or "").suffix.lower()
            kind = ArtifactKind.MAP.value if suffix == ".map" else ArtifactKind.ESQL.value
            for module in transformation.esql_modules:
                artifacts.append(
                    ArtifactRef(
                        artifact_id=_aid(kind, module.name),
                        kind=kind,
                        name=module.name,
                        source_file=transformation.source_file or module.source_file,
                        supported=self._supported("esql" if kind == ArtifactKind.ESQL.value else "map"),
                        metadata={"functions": list(module.functions), "routine_count": len(module.functions)},
                    )
                )
            if not transformation.esql_modules and transformation.name:
                artifacts.append(
                    ArtifactRef(
                        artifact_id=_aid(kind, transformation.name),
                        kind=kind,
                        name=transformation.name,
                        source_file=transformation.source_file,
                        supported=self._supported("map"),
                    )
                )
        for schema in project.schemas:
            artifacts.append(
                ArtifactRef(
                    artifact_id=_aid(ArtifactKind.XSD.value, schema.name),
                    kind=ArtifactKind.XSD.value,
                    name=schema.name,
                    source_file=schema.source_file,
                    supported=self._supported("xsd"),
                    metadata={"field_count": len(schema.fields)},
                )
            )
        for service in project.services:
            artifacts.append(
                ArtifactRef(
                    artifact_id=_aid(ArtifactKind.WSDL.value, service.name),
                    kind=ArtifactKind.WSDL.value,
                    name=service.name,
                    source_file=service.source_file,
                    supported=self._supported("wsdl"),
                    metadata={"operation_count": len(service.operations)},
                )
            )
        for asset in project.java_assets:
            class_name = asset.classes[0] if asset.classes else Path(asset.source_file).stem
            fqcn = f"{asset.package}.{class_name}" if asset.package else class_name
            artifacts.append(
                ArtifactRef(
                    artifact_id=_aid(ArtifactKind.JAVA.value, fqcn),
                    kind=ArtifactKind.JAVA.value,
                    name=fqcn,
                    source_file=asset.source_file,
                    supported=self._supported("java"),
                    metadata={"uses_mb_api": asset.uses_mb_api, "imports": list(asset.imports)},
                )
            )
            for jar in asset.jars:
                artifacts.append(
                    ArtifactRef(
                        artifact_id=_aid(ArtifactKind.LIBRARY.value, Path(jar).name),
                        kind=ArtifactKind.LIBRARY.value,
                        name=Path(jar).name,
                        source_file=jar,
                        supported=True,
                    )
                )
        for path in project.source_files:
            lower = path.lower()
            if lower.endswith(".bar"):
                artifacts.append(
                    ArtifactRef(
                        artifact_id=_aid(ArtifactKind.BAR.value, Path(path).name),
                        kind=ArtifactKind.BAR.value,
                        name=Path(path).name,
                        source_file=path,
                        supported=self._supported("bar"),
                    )
                )
            elif lower.endswith(".policy"):
                artifacts.append(
                    ArtifactRef(
                        artifact_id=_aid(ArtifactKind.POLICY.value, Path(path).name),
                        kind=ArtifactKind.POLICY.value,
                        name=Path(path).name,
                        source_file=path,
                        supported=self._supported("policy"),
                    )
                )
        self._index_transport_and_data_artifacts(project, artifacts)
        return artifacts

    def _supported(self, key: str) -> bool:
        return bool(self._types.get(key, {}).get("supported", True))

    def _index_transport_and_data_artifacts(self, project: MigrationProject, artifacts: list[ArtifactRef]) -> None:
        seen_queues: set[str] = set()
        seen_http: set[str] = set()
        seen_db: set[str] = set()
        for flow in [*project.flows, *project.subflows]:
            for node in flow.nodes:
                cfg = node.configuration or {}
                if node.kind in {NodeKind.MQ_INPUT, NodeKind.MQ_OUTPUT, NodeKind.MQ_GET}:
                    queue = str(cfg.get("queueName") or cfg.get("queue") or cfg.get("destinationQueue") or "")
                    if queue and queue not in seen_queues:
                        seen_queues.add(queue)
                        artifacts.append(
                            ArtifactRef(
                                artifact_id=_aid(ArtifactKind.QUEUE.value, queue),
                                kind=ArtifactKind.QUEUE.value,
                                name=queue,
                                owner_flow=flow.name,
                                metadata={"transport": "MQ"},
                            )
                        )
                if node.kind in {NodeKind.HTTP_INPUT, NodeKind.HTTP_REQUEST}:
                    endpoint = str(cfg.get("path") or cfg.get("url") or cfg.get("urlSpecifier") or "")
                    if endpoint and endpoint not in seen_http:
                        seen_http.add(endpoint)
                        artifacts.append(
                            ArtifactRef(
                                artifact_id=_aid(ArtifactKind.HTTP_ENDPOINT.value, endpoint),
                                kind=ArtifactKind.HTTP_ENDPOINT.value,
                                name=endpoint,
                                owner_flow=flow.name,
                                metadata={"transport": "HTTP"},
                            )
                        )
                if node.kind == NodeKind.DATABASE:
                    db_name = str(cfg.get("dataSource") or cfg.get("databaseName") or node.name)
                    if db_name not in seen_db:
                        seen_db.add(db_name)
                        artifacts.append(
                            ArtifactRef(
                                artifact_id=_aid(ArtifactKind.DATABASE.value, db_name),
                                kind=ArtifactKind.DATABASE.value,
                                name=db_name,
                                owner_flow=flow.name,
                            )
                        )

    @staticmethod
    def resolve_esql_reference(expr: str) -> tuple[str | None, str | None]:
        try:
            module, routine = parse_compute_expression(expr)
            return module, routine
        except Exception:
            return None, None

    @staticmethod
    def normalize_name(value: str) -> str:
        return normalize_esql_name(value)
