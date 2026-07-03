"""Construct project dependency graph from inventory."""
from __future__ import annotations

from migration.iib.intelligence.artifact_inventory import ArtifactInventoryBuilder, _aid
from migration.iib.intelligence.project_graph_models import ArtifactKind, ArtifactRef, DependencyEdge, TransportLink
from migration.iib.ir.iib_ir_models import MigrationProject, NodeKind


class DependencyGraphBuilder:
    def build(
        self,
        project: MigrationProject,
        artifacts: list[ArtifactRef],
    ) -> tuple[list[DependencyEdge], list[TransportLink]]:
        by_name = {item.name: item for item in artifacts}
        by_id = {item.artifact_id: item for item in artifacts}
        edges: list[DependencyEdge] = []

        app_id = _aid(ArtifactKind.APPLICATION.value, project.name)
        for flow in project.flows:
            flow_id = _aid(ArtifactKind.FLOW.value, flow.name)
            edges.append(DependencyEdge(source_id=app_id, target_id=flow_id, dependency_type="contains", evidence=flow.name))
            for node in flow.nodes:
                node_id = _aid(ArtifactKind.NODE.value, f"{flow.name}.{node.name}")
                edges.append(DependencyEdge(source_id=flow_id, target_id=node_id, dependency_type="contains", evidence=node.name))
                edges.extend(self._node_dependencies(project, flow.name, node, node_id, artifacts, by_name))

        for subflow in project.subflows:
            subflow_id = _aid(ArtifactKind.SUBFLOW.value, subflow.name)
            edges.append(DependencyEdge(source_id=app_id, target_id=subflow_id, dependency_type="contains", evidence=subflow.name))
            for node in subflow.nodes:
                node_id = _aid(ArtifactKind.NODE.value, f"{subflow.name}.{node.name}")
                edges.extend(self._node_dependencies(project, subflow.name, node, node_id, artifacts, by_name))

        for service in project.services:
            service_id = _aid(ArtifactKind.WSDL.value, service.name)
            for schema_ns in service.schemas:
                for artifact in artifacts:
                    if artifact.kind != ArtifactKind.XSD.value:
                        continue
                    schema_meta = self._schema_namespace(artifact, project)
                    if schema_ns and schema_ns == schema_meta:
                        edges.append(
                            DependencyEdge(
                                source_id=service_id,
                                target_id=artifact.artifact_id,
                                dependency_type="schema_reference",
                                evidence=schema_ns,
                            )
                        )
                        break

        transport_links = self._transport_links(project)
        edges.extend(self._transitive_closure(edges))
        return edges, transport_links

    def _node_dependencies(
        self,
        project: MigrationProject,
        flow_name: str,
        node,
        node_id: str,
        artifacts: list[ArtifactRef],
        by_name: dict[str, ArtifactRef],
    ) -> list[DependencyEdge]:
        edges: list[DependencyEdge] = []
        cfg = node.configuration or {}
        if node.kind == NodeKind.COMPUTE:
            expr = str(cfg.get("computeExpression") or "")
            module_name, _routine = ArtifactInventoryBuilder.resolve_esql_reference(expr)
            if module_name:
                target = self._find_esql_artifact(artifacts, module_name)
                if target:
                    edges.append(
                        DependencyEdge(
                            source_id=node_id,
                            target_id=target.artifact_id,
                            dependency_type="uses_esql",
                            evidence=expr,
                        )
                    )
        if node.kind == NodeKind.JAVA_COMPUTE:
            java_class = str(cfg.get("javaClass") or "")
            target = self._find_java_artifact(artifacts, java_class)
            if target:
                edges.append(
                    DependencyEdge(
                        source_id=node_id,
                        target_id=target.artifact_id,
                        dependency_type="uses_java",
                        evidence=java_class,
                    )
                )
        if node.kind in {NodeKind.MQ_INPUT, NodeKind.MQ_OUTPUT, NodeKind.MQ_GET}:
            queue = str(cfg.get("queueName") or cfg.get("queue") or cfg.get("destinationQueue") or "")
            if queue:
                qid = _aid(ArtifactKind.QUEUE.value, queue)
                edges.append(DependencyEdge(source_id=node_id, target_id=qid, dependency_type="uses_queue", evidence=queue))
        if node.kind in {NodeKind.HTTP_INPUT, NodeKind.HTTP_REQUEST}:
            endpoint = str(cfg.get("path") or cfg.get("url") or cfg.get("urlSpecifier") or "")
            if endpoint:
                hid = _aid(ArtifactKind.HTTP_ENDPOINT.value, endpoint)
                edges.append(DependencyEdge(source_id=node_id, target_id=hid, dependency_type="uses_http", evidence=endpoint))
        if node.kind == NodeKind.DATABASE:
            db_name = str(cfg.get("dataSource") or cfg.get("databaseName") or node.name)
            db_id = _aid(ArtifactKind.DATABASE.value, db_name)
            edges.append(DependencyEdge(source_id=node_id, target_id=db_id, dependency_type="uses_database", evidence=db_name))
        callable = str(cfg.get("callableName") or cfg.get("subflowName") or "")
        if callable and by_name.get(callable):
            edges.append(
                DependencyEdge(
                    source_id=node_id,
                    target_id=_aid(ArtifactKind.SUBFLOW.value, callable),
                    dependency_type="calls_subflow",
                    evidence=callable,
                )
            )
        return edges

    def _find_esql_artifact(self, artifacts: list[ArtifactRef], module_name: str) -> ArtifactRef | None:
        key = ArtifactInventoryBuilder.normalize_name(module_name)
        for item in artifacts:
            if item.kind not in {ArtifactKind.ESQL.value, ArtifactKind.MAP.value}:
                continue
            if ArtifactInventoryBuilder.normalize_name(item.name) == key:
                return item
        return None

    def _find_java_artifact(self, artifacts: list[ArtifactRef], java_class: str) -> ArtifactRef | None:
        simple = java_class.rsplit(".", 1)[-1]
        for item in artifacts:
            if item.kind != ArtifactKind.JAVA.value:
                continue
            if item.name == java_class or item.name.endswith(f".{simple}") or item.name == simple:
                return item
        return None

    def _schema_namespace(self, artifact: ArtifactRef, project: MigrationProject) -> str:
        for schema in project.schemas:
            if schema.source_file and artifact.name in schema.source_file:
                return str(schema.restrictions.get("targetNamespace") or "")
            if schema.name == artifact.name:
                return str(schema.restrictions.get("targetNamespace") or "")
        return ""

    def _transport_links(self, project: MigrationProject) -> list[TransportLink]:
        producers: dict[tuple[str, str], list[str]] = {}
        consumers: dict[tuple[str, str], list[str]] = {}
        for flow in [*project.flows, *project.subflows]:
            for node in flow.nodes:
                endpoint = self._transport_endpoint(node)
                if not endpoint:
                    continue
                key, role = endpoint
                item = f"{flow.name}/{node.name}"
                if role == "producer":
                    producers.setdefault(key, []).append(item)
                else:
                    consumers.setdefault(key, []).append(item)
        links: list[TransportLink] = []
        for kind, name in sorted(set(producers) | set(consumers)):
            prod = sorted(producers.get((kind, name), []))
            cons = sorted(consumers.get((kind, name), []))
            status = "linked" if prod and cons else ("orphan_producer" if prod else "orphan_consumer")
            links.append(
                TransportLink(
                    link_id=f"transport:{kind}:{name}",
                    kind=kind,
                    name=name,
                    producers=prod,
                    consumers=cons,
                    status=status,
                )
            )
        return links

    def _transport_endpoint(self, node) -> tuple[tuple[str, str], str] | None:
        cfg = node.configuration or {}
        if node.kind == NodeKind.MQ_INPUT:
            return (("MQ", str(cfg.get("queueName") or cfg.get("queue") or "")), "consumer")
        if node.kind == NodeKind.MQ_OUTPUT:
            return (("MQ", str(cfg.get("queueName") or cfg.get("destinationQueue") or "")), "producer")
        if node.kind == NodeKind.HTTP_INPUT:
            return (("HTTP", str(cfg.get("path") or cfg.get("urlSpecifier") or "")), "consumer")
        if node.kind == NodeKind.HTTP_REQUEST:
            return (("HTTP", str(cfg.get("path") or cfg.get("url") or "")), "producer")
        if node.kind == NodeKind.FILE_INPUT:
            return (("FILE", str(cfg.get("inputDirectory") or "")), "consumer")
        if node.kind == NodeKind.FILE_OUTPUT:
            return (("FILE", str(cfg.get("outputDirectory") or "")), "producer")
        return None

    def _transport_edges(self, links: list[TransportLink]) -> list[DependencyEdge]:
        edges: list[DependencyEdge] = []
        for link in links:
            qid = _aid(ArtifactKind.QUEUE.value if link.kind == "MQ" else ArtifactKind.HTTP_ENDPOINT.value, link.name)
            for producer in link.producers:
                edges.append(DependencyEdge(source_id=producer, target_id=qid, dependency_type="produces_to", evidence=link.name))
            for consumer in link.consumers:
                edges.append(DependencyEdge(source_id=qid, target_id=consumer, dependency_type="consumes_from", evidence=link.name))
        return edges

    def _transitive_closure(self, edges: list[DependencyEdge]) -> list[DependencyEdge]:
        direct = {(edge.source_id, edge.target_id, edge.dependency_type) for edge in edges if not edge.transitive}
        graph: dict[str, set[str]] = {}
        for source, target, _kind in direct:
            graph.setdefault(source, set()).add(target)
        transitive: list[DependencyEdge] = []
        for start in graph:
            reachable = self._reachable(graph, start)
            for target in reachable:
                if (start, target, "depends_on") not in direct and start != target:
                    transitive.append(
                        DependencyEdge(
                            source_id=start,
                            target_id=target,
                            dependency_type="depends_on",
                            evidence="transitive",
                            transitive=True,
                        )
                    )
        return transitive

    @staticmethod
    def _reachable(graph: dict[str, set[str]], start: str) -> set[str]:
        seen: set[str] = set()
        stack = list(graph.get(start, set()))
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            stack.extend(graph.get(node, set()))
        return seen
