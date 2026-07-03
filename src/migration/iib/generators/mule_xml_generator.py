"""Mule 4 XML generator – uses knowledge base for node mappings and connector templates."""
from __future__ import annotations

import os
import re
from collections import defaultdict, deque
from xml.sax.saxutils import escape

from migration.iib.generators.mule_names import MuleNames
from migration.iib.generators.compute_processor_generator import ComputeProcessorGenerator
from migration.iib.generators.conversion_plan_renderer import ConversionPlanRenderer
from migration.iib.generators.expression_utils import esql_to_dw_simple
from migration.iib.engines.palette_conversion_engine import PaletteConversionEngine
from migration.iib.ir.iib_ir_models import Connection, Flow, MigrationProject, Node, NodeKind
from migration.iib.knowledge.loader import KnowledgeLoader
from migration.iib.knowledge.models.conversion_plan import ConversionPlan


class MuleXMLGenerator:
    _CORE_NS = {
        "xmlns": "http://www.mulesoft.org/schema/mule/core",
        "xmlns:doc": "http://www.mulesoft.org/schema/mule/documentation",
        "xmlns:ee": "http://www.mulesoft.org/schema/mule/ee/core",
    }
    _XSI = "xmlns:xsi=\"http://www.w3.org/2001/XMLSchema-instance\""

    def __init__(self, use_conversion_plans: bool | None = None) -> None:
        self._kb = KnowledgeLoader()
        self._compute_gen = ComputeProcessorGenerator()
        self._dwl_artifacts: dict[str, str] = {}
        self._conversion_plans: dict[str, ConversionPlan] = {}
        if use_conversion_plans is None:
            use_conversion_plans = os.getenv("ENABLE_CONVERSION_PLANS", "").lower() in {"1", "true", "yes"}
        self._use_conversion_plans = use_conversion_plans
        self._plan_renderer = ConversionPlanRenderer(self._compute_gen)
        if self._use_conversion_plans:
            self._palette_engine = PaletteConversionEngine(self._kb.registry)
        else:
            self._palette_engine = None

    @property
    def dwl_artifacts(self) -> dict[str, str]:
        return self._dwl_artifacts

    @property
    def conversion_plans(self) -> dict[str, ConversionPlan]:
        return self._conversion_plans

    @property
    def use_conversion_plans(self) -> bool:
        return self._use_conversion_plans

    def generate(self, project: MigrationProject) -> str:
        if self._use_conversion_plans:
            self._attach_conversion_plans(project)
        ns_map = dict(self._CORE_NS)
        ns_map.update(self._detect_namespaces(project))
        lines = [self._root_start(ns_map)]
        for flow in [*(project.flows or [Flow(name=f"{project.name}-flow")]), *project.subflows]:
            lines.extend(self._flow(flow, project))
        lines.append("</mule>")
        return "\n".join(line for line in lines if line is not None) + "\n"

    def generate_artifacts(self, project: MigrationProject) -> dict[str, str]:
        flows = [*(project.flows or [Flow(name=f"{project.name}-flow")]), *project.subflows]
        if not flows:
            flows = [Flow(name=f"{project.name}-flow")]

        if self._use_conversion_plans:
            self._attach_conversion_plans(project)

        artifacts: dict[str, str] = {}
        self._dwl_artifacts = {}
        ns_map = dict(self._CORE_NS)
        ns_map.update(self._detect_namespaces(project))
        used_paths: set[str] = set()
        for flow in flows:
            safe_name = self._safe_name(flow.name or f"{project.name}-flow")
            relative_path = self._unique_flow_path(safe_name, used_paths)
            lines = [self._root_start(ns_map), *self._flow(flow, project), "</mule>"]
            artifacts[relative_path] = "\n".join(line for line in lines if line is not None) + "\n"
        return artifacts

    def _attach_conversion_plans(self, project: MigrationProject) -> None:
        """Populate ConversionPlans on supported nodes."""
        if self._palette_engine is None:
            return
        from migration.iib.engines.migration_context import MigrationContext

        context = MigrationContext(project=project, registry=self._kb.registry)
        self._conversion_plans = self._palette_engine.convert_project(context)

    def _ensure_conversion_plan(self, node: Node, project: MigrationProject) -> ConversionPlan | None:
        if node.conversion_plan is not None:
            return node.conversion_plan
        if self._palette_engine is None or not self._palette_engine.supports(node):
            return None
        from migration.iib.engines.migration_context import MigrationContext

        context = MigrationContext(project=project, registry=self._kb.registry)
        plan = self._palette_engine.convert(node, context)
        if plan:
            node.conversion_plan = plan
            self._conversion_plans[node.id or node.name] = plan
        return plan

    def _collect_plans(self, project: MigrationProject) -> list[ConversionPlan]:
        plans: list[ConversionPlan] = []
        for flow in [*project.flows, *project.subflows]:
            for node in flow.nodes:
                if node.conversion_plan:
                    plans.append(node.conversion_plan)
        plans.extend(plan for plan in self._conversion_plans.values() if plan not in plans)
        return plans

    # ------------------------------------------------------------------
    # Namespace detection
    # ------------------------------------------------------------------
    def _detect_namespaces(self, project: MigrationProject) -> dict[str, str]:
        connectors: set[str] = set()
        all_flows = [*(project.flows or []), *project.subflows]
        for flow in all_flows:
            for node in flow.nodes:
                conn = self._kb.get_mule_connector(node.kind.value)
                if conn:
                    connectors.add(conn)
        ns: dict[str, str] = {}
        for c in connectors:
            prefix, url, _ = self._kb.get_connector_namespace(self._connector_key(c))
            if url:
                ns[f"xmlns:{prefix}"] = url
        if self._use_conversion_plans:
            ns.update(self._plan_renderer.collect_namespaces(self._collect_plans(project)))
        # always include these
        ns.update({
            "xmlns:http": "http://www.mulesoft.org/schema/mule/http",
            "xmlns:ibm-mq": "http://www.mulesoft.org/schema/mule/ibm-mq",
            "xmlns:jms": "http://www.mulesoft.org/schema/mule/jms",
            "xmlns:file": "http://www.mulesoft.org/schema/mule/file",
            "xmlns:sftp": "http://www.mulesoft.org/schema/mule/sftp",
            "xmlns:db": "http://www.mulesoft.org/schema/mule/db",
            "xmlns:wsc": "http://www.mulesoft.org/schema/mule/wsc",
            "xmlns:apikit-soap": "http://www.mulesoft.org/schema/mule/apikit-soap",
            "xmlns:java": "http://www.mulesoft.org/schema/mule/java",
            "xmlns:sockets": "http://www.mulesoft.org/schema/mule/sockets",
            "xmlns:vm": "http://www.mulesoft.org/schema/mule/vm",
            "xmlns:validation": "http://www.mulesoft.org/schema/mule/validation",
        })
        return ns

    def _root_start(self, ns_map: dict[str, str]) -> str:
        attrs = " ".join(f'{k}="{v}"' for k, v in ns_map.items())
        return f"<mule {attrs} {self._XSI}>"

    def _unique_flow_path(self, flow_name: str, used_paths: set[str]) -> str:
        base = flow_name or "flow"
        path = f"src/main/mule/flows/{base}.xml"
        counter = 2
        while path in used_paths:
            path = f"src/main/mule/flows/{base}_{counter}.xml"
            counter += 1
        used_paths.add(path)
        return path

    @staticmethod
    def _connector_key(mule_connector: str) -> str:
        return mule_connector.replace("mule-", "").replace("-connector", "").replace("-module", "")

    # ------------------------------------------------------------------
    # Flow generation
    # ------------------------------------------------------------------
    def _flow(self, flow: Flow, project: MigrationProject) -> list[str]:
        lines: list[str] = []
        for root, node_ids in self._flow_component_plan(flow):
            lines.extend(self._flow_component(flow, project, root=root, node_ids=node_ids))
        return lines

    def _flow_component(self, flow: Flow, project: MigrationProject, root: Node | None = None, node_ids: set[str] | None = None) -> list[str]:
        tag = "sub-flow" if flow.source == "IIB_SUBFLOW" else "flow"
        is_subflow = tag == "sub-flow"
        lines: list[str] = []
        flow_name = self._safe_name(flow.name)
        if root and root.name and self._safe_name(root.name) != flow_name:
            flow_name = self._safe_name(f"{flow.name}__{root.name}")
        error_ref = MuleNames(project).global_error_handler

        if is_subflow:
            lines.append(f'  <{tag} name="{flow_name}" doc:name="{flow_name}">')
        else:
            lines.append(f'  <{tag} name="{flow_name}" doc:name="{flow_name}" errorHandlerRef="{error_ref}">')

        has_error_handler = self._has_error_handler(flow, node_ids)
        transaction_action = "NONE"

        for line in self._graph_components(flow, project, root=root, node_ids=node_ids):
            lines.append(f"    {line}")

        if not flow.nodes:
            lines.append(f'    <logger level="INFO" message="Empty flow: {flow_name}" doc:name="Placeholder"/>')

        if has_error_handler:
            lines.append("    <error-handler>")
            lines.append('      <on-error-propagate type="ANY" enableNotifications="true">')
            lines.append('        <logger level="ERROR" message="#[error.description]" doc:name="Log Error"/>')
            lines.extend(f"        {line}" for line in self._error_route_components(flow, project, node_ids=node_ids))
            lines.append("      </on-error-propagate>")
            lines.append("    </error-handler>")

        lines.append(f"  </{tag}>")
        return lines

    def _flow_component_plan(self, flow: Flow) -> list[tuple[Node | None, set[str] | None]]:
        """Split one IIB msgflow into entry-driven Mule flows.

        ACE/IIB files may contain disconnected listeners in the same .msgflow. Each
        real entry component should become its own Mule flow while shared downstream
        publishing semantics remain visible in every entry path.
        """
        if not flow.nodes:
            return [(None, None)]
        if flow.source == "IIB_SUBFLOW" or not flow.connections or any(not node.id for node in flow.nodes):
            return [(None, None)]

        graph = self._flow_graph(flow)
        error_target_ids = {
            route.target_node
            for route in flow.error_routes
            if route.target_node in graph["nodes"]  # type: ignore[operator]
        }
        roots = self._entry_roots(flow, graph)
        if not roots:
            return [(None, None)]

        assigned_roots: set[str] = set()
        covered: set[str] = set()
        plan: list[tuple[Node | None, set[str] | None]] = []
        for root in roots:
            if root.id in assigned_roots:
                continue
            reachable = self._reachable_node_ids(root.id, graph)
            if not reachable:
                reachable = {root.id}
            plan.append((root, reachable))
            assigned_roots.add(root.id)
            covered.update(reachable)

        for node in self._topological_nodes(flow):
            if node.id in covered:
                continue
            if node.id in error_target_ids:
                continue
            reachable = self._reachable_node_ids(node.id, graph) or {node.id}
            plan.append((node, reachable))
            covered.update(reachable)

        return plan or [(None, None)]

    def _has_error_handler(self, flow: Flow, node_ids: set[str] | None = None) -> bool:
        if not flow.error_routes:
            return False
        if node_ids is None:
            return True
        return any(route.source_node in node_ids for route in flow.error_routes)

    def _error_route_components(self, flow: Flow, project: MigrationProject, node_ids: set[str] | None = None) -> list[str]:
        node_by_id = {node.id: node for node in flow.nodes or []}
        lines: list[str] = []
        rendered_targets: set[str] = set()
        for route in flow.error_routes:
            if node_ids is not None and route.source_node not in node_ids:
                continue
            target = node_by_id.get(route.target_node)
            if not target or target.id in rendered_targets:
                continue
            rendered_targets.add(target.id)
            lines.append(f'<!-- IIB catch/failure route from {self._safe_name(route.source_node)} to {self._safe_name(target.name)} -->')
            lines.extend(self._component(target, flow, project))
        if not lines:
            lines.append('<!-- IIB catch/failure terminal: review original error route mapping -->')
        return lines

    def _graph_components(self, flow: Flow, project: MigrationProject, root: Node | None = None, node_ids: set[str] | None = None) -> list[str]:
        flow_nodes = [node for node in (flow.nodes or []) if node_ids is None or node.id in node_ids]
        if not flow.connections or any(not node.id for node in flow_nodes):
            lines: list[str] = []
            for node in flow_nodes:
                lines.extend(self._component(node, flow, project))
            return lines

        graph = self._flow_graph(flow, node_ids=node_ids)
        node_by_id = graph["nodes"]
        incoming = graph["incoming"]
        error_target_ids = {
            route.target_node
            for route in flow.error_routes
            if node_ids is None or route.target_node in node_by_id
        }
        if root and root.id in node_by_id and root.id not in error_target_ids:
            roots = [root]
        else:
            roots = self._entry_roots(flow, graph, node_ids=node_ids)
        if not roots:
            roots = [node for node in self._topological_nodes(flow, node_ids=node_ids)[:1] if node.id in node_by_id]

        lines: list[str] = []
        rendered_roots: set[str] = set()
        rendered_ids = graph["rendered"]
        for root in roots:
            if root.id in rendered_ids:
                continue
            rendered_roots.add(root.id)
            lines.extend(self._render_path(root.id, flow, project, graph, path=set(), depth=0))

        # Keep any disconnected or cyclic leftovers visible for manual review.
        for node in self._topological_nodes(flow, node_ids=node_ids):
            if node.id not in rendered_ids and node.id not in rendered_roots and node.id not in error_target_ids:
                lines.append(f'<!-- Disconnected IIB node retained for review: {escape(node.name)} -->')
                lines.extend(self._render_path(node.id, flow, project, graph, path=set(), depth=0))
        return lines

    def _render_path(
        self,
        node_id: str,
        flow: Flow,
        project: MigrationProject,
        graph: dict[str, object],
        path: set[str],
        depth: int,
    ) -> list[str]:
        node_by_id: dict[str, Node] = graph["nodes"]  # type: ignore[assignment]
        outgoing: dict[str, list[Connection]] = graph["outgoing"]  # type: ignore[assignment]
        rendered_ids: set[str] = graph["rendered"]  # type: ignore[assignment]
        node = node_by_id.get(node_id)
        if not node:
            return []
        if node_id in path:
            return [f'<!-- Cycle detected at {escape(node.name)}; review original IIB connection graph -->']
        if node_id in rendered_ids:
            return [f'<!-- IIB connection rejoins already rendered node: {escape(node.name)} -->']

        rendered_ids.add(node_id)
        lines = list(self._component(node, flow, project))
        next_edges = outgoing.get(node_id, [])
        if not next_edges:
            return lines

        next_path = {*path, node_id}
        if len(next_edges) == 1:
            lines.extend(self._render_path(next_edges[0].target_node, flow, project, graph, next_path, depth + 1))
            return lines

        lines.extend(self._branch_components(node, next_edges, flow, project, graph, next_path, depth + 1))
        return lines

    def _branch_components(
        self,
        node: Node,
        edges: list[Connection],
        flow: Flow,
        project: MigrationProject,
        graph: dict[str, object],
        path: set[str],
        depth: int,
    ) -> list[str]:
        if self._is_parallel_fanout(node, edges, graph):
            return self._scatter_gather_fanout(node, edges, flow, project, graph, path, depth)

        lines = [f'<choice doc:name="Route from {escape(node.name)}">']
        sorted_edges = sorted(edges, key=lambda edge: self._terminal_role(edge.source_terminal))
        for index, edge in enumerate(sorted_edges):
            terminal = self._terminal_role(edge.source_terminal)
            target = graph["nodes"].get(edge.target_node)  # type: ignore[index,union-attr]
            route_lines = self._render_path(edge.target_node, flow, project, graph, path, depth + 1)
            if index < len(sorted_edges) - 1:
                lines.append(f'  <when expression="{self._branch_expression(node, edge, terminal)}">')
                lines.append(f'    <!-- TODO: Map IIB terminal {escape(edge.source_terminal)} to the original ESQL/route condition -->')
                if target:
                    lines.append(f'    <!-- Target: {escape(target.name)} -->')
                lines.extend(f"    {line}" for line in route_lines)
                lines.append("  </when>")
            else:
                lines.append("  <otherwise>")
                lines.append(f'    <!-- Default branch for IIB terminal {escape(edge.source_terminal)} -->')
                if target:
                    lines.append(f'    <!-- Target: {escape(target.name)} -->')
                lines.extend(f"    {line}" for line in route_lines)
                lines.append("  </otherwise>")
        lines.append("</choice>")
        return lines

    def _is_parallel_fanout(self, node: Node, edges: list[Connection], graph: dict[str, object]) -> bool:
        if node.kind in {NodeKind.FILTER, NodeKind.ROUTE}:
            return False
        if len(edges) < 2:
            return False
        node_by_id: dict[str, Node] = graph["nodes"]  # type: ignore[assignment]
        business_edges = [
            edge
            for edge in edges
            if not self._is_error_terminal(edge.source_terminal)
            and not self._is_error_terminal(edge.target_terminal)
        ]
        if len(business_edges) != len(edges):
            return False
        if any(edge.properties.get("condition") or edge.properties.get("expression") for edge in edges):
            return False
        if any(node_by_id.get(edge.target_node) and node_by_id[edge.target_node].kind == NodeKind.THROW for edge in edges):
            return False
        terminal_roles = {self._terminal_role(edge.source_terminal) for edge in edges}
        return all(role == "out" or re.fullmatch(r"out\d+", role or "") for role in terminal_roles)

    def _scatter_gather_fanout(
        self,
        node: Node,
        edges: list[Connection],
        flow: Flow,
        project: MigrationProject,
        graph: dict[str, object],
        path: set[str],
        depth: int,
    ) -> list[str]:
        lines = [f'<scatter-gather doc:name="Fan out from {escape(node.name)}">']
        sorted_edges = sorted(edges, key=lambda edge: self._terminal_role(edge.source_terminal))
        for edge in sorted_edges:
            target = graph["nodes"].get(edge.target_node)  # type: ignore[index,union-attr]
            route_lines = self._render_path(edge.target_node, flow, project, graph, path, depth + 1)
            lines.append("  <route>")
            lines.append(f'    <!-- IIB terminal {escape(edge.source_terminal)} rendered as parallel route -->')
            if target:
                lines.append(f'    <!-- Target: {escape(target.name)} -->')
            lines.extend(f"    {line}" for line in route_lines)
            lines.append("  </route>")
        lines.append("</scatter-gather>")
        return lines

    def _branch_expression(self, node: Node, edge: Connection, terminal: str) -> str:
        cfg = node.configuration or {}
        if node.kind == NodeKind.FILTER:
            condition = esql_to_dw_simple(cfg.get("filterExpression", "payload != null"))
            if terminal in {"out", "true"}:
                return f"#[{condition}]"
            return f"#[not ({condition})]"
        condition = edge.properties.get("condition") or edge.properties.get("expression")
        if condition:
            return f"#[{esql_to_dw_simple(str(condition))}]"
        return f"#[(vars.iibRoute default '') == '{escape(terminal)}']"

    def _flow_graph(self, flow: Flow, node_ids: set[str] | None = None) -> dict[str, object]:
        nodes = {
            node.id: node
            for node in (flow.nodes or [])
            if node_ids is None or node.id in node_ids
        }
        outgoing: dict[str, list[Connection]] = defaultdict(list)
        incoming: dict[str, int] = {node_id: 0 for node_id in nodes}
        for connection in flow.connections:
            if connection.source_node not in nodes or connection.target_node not in nodes:
                continue
            if self._is_error_terminal(connection.source_terminal) or self._is_error_terminal(connection.target_terminal):
                continue
            outgoing[connection.source_node].append(connection)
            incoming[connection.target_node] = incoming.get(connection.target_node, 0) + 1
        return {"nodes": nodes, "outgoing": outgoing, "incoming": incoming, "rendered": set()}

    def _entry_roots(self, flow: Flow, graph: dict[str, object], node_ids: set[str] | None = None) -> list[Node]:
        node_by_id: dict[str, Node] = graph["nodes"]  # type: ignore[assignment]
        incoming: dict[str, int] = graph["incoming"]  # type: ignore[assignment]
        error_target_ids = {
            route.target_node
            for route in flow.error_routes
            if route.target_node in node_by_id and (node_ids is None or route.target_node in node_ids)
        }
        roots = [
            node
            for node in (flow.nodes or [])
            if node.id in node_by_id
            and node.id not in error_target_ids
            and (node_ids is None or node.id in node_ids)
            and self._is_source_node(node)
        ]
        roots.extend(
            node
            for node in (flow.nodes or [])
            if node.id in node_by_id
            and node.id not in error_target_ids
            and (node_ids is None or node.id in node_ids)
            and incoming.get(node.id, 0) == 0
            and node.id not in {root.id for root in roots}
        )
        return roots

    def _reachable_node_ids(self, root_id: str, graph: dict[str, object]) -> set[str]:
        outgoing: dict[str, list[Connection]] = graph["outgoing"]  # type: ignore[assignment]
        nodes: dict[str, Node] = graph["nodes"]  # type: ignore[assignment]
        visited: set[str] = set()
        queue: deque[str] = deque([root_id])
        while queue:
            node_id = queue.popleft()
            if node_id in visited or node_id not in nodes:
                continue
            visited.add(node_id)
            for edge in outgoing.get(node_id, []):
                if edge.target_node not in visited:
                    queue.append(edge.target_node)
        return visited

    # ------------------------------------------------------------------
    # Component mapping using knowledge base
    # ------------------------------------------------------------------
    def _component(self, node: Node, flow: Flow, project: MigrationProject) -> list[str]:
        kind = node.kind
        cfg = node.configuration or {}
        name = escape(node.name or kind.value)
        names = MuleNames(project)

        if self._use_conversion_plans:
            plan = self._ensure_conversion_plan(node, project)
            if plan and plan.processors:
                result = self._plan_renderer.render(
                    plan,
                    names=names,
                    doc_name=name,
                    safe_name=self._safe_name(node.name or kind.value),
                )
                self._dwl_artifacts.update(result.dwl_files)
                return result.xml_lines

        if kind == NodeKind.COMPUTE:
            result = self._compute_gen.generate(node, project)
            self._dwl_artifacts.update(result.dwl_files)
            return result.xml_lines

        # Use knowledge base for migration pattern if available
        pattern = self._kb.get_migration_pattern(kind.value)
        if pattern:
            return self._render_pattern(pattern, node, cfg, name, project)

        # Fallback: generate by category
        node_info = self._kb.get_node(kind.value)
        category = node_info.get("category", "unknown") if node_info else "unknown"

        # INPUT nodes
        if kind == NodeKind.MQ_INPUT:
            queue = cfg.get("queueName", "${ibmmq.queue.input}")
            return [
                f'<ibm-mq:listener config-ref="{names.ibm_mq_config}" destination="{queue}" '
                f'numberOfConsumers="4" transactionalAction="ALWAYS_BEGIN" doc:name="{name}"/>'
            ]
        if kind == NodeKind.MQ_GET:
            queue = cfg.get("queueName", "${ibmmq.queue.input}")
            return [f'<ibm-mq:consume config-ref="{names.ibm_mq_config}" destination="{queue}" doc:name="{name}"/>']
        if kind == NodeKind.JMS_INPUT:
            dest = cfg.get("destination", "${jms.destination}")
            return [f'<jms:listener config-ref="{names.jms_config}" destination="{dest}" doc:name="{name}"/>']
        if kind == NodeKind.HTTP_INPUT:
            path = cfg.get("path", cfg.get("httpPath", "/*"))
            methods = cfg.get("httpMethodRestriction", "GET,POST,PUT,DELETE")
            return [
                f'<http:listener config-ref="{names.http_listener_config}" path="{path}" '
                f'allowedMethods="{methods}" doc:name="{name}"/>'
            ]
        if kind == NodeKind.SOAP_INPUT:
            return [
                f'<apikit-soap:router config-ref="{names.soapkit_config}" doc:name="{name}"/>'
            ]
        if kind == NodeKind.FILE_INPUT:
            directory = cfg.get("inputDirectory", "${file.workingDir}")
            return [f'<file:listener config-ref="{names.file_config}" directory="{directory}" doc:name="{name}"/>']
        if kind == NodeKind.TIMEOUT_NOTIFICATION:
            interval = cfg.get("interval", "1000")
            unit = cfg.get("intervalUnit", "MILLISECONDS")
            return [
                f'<scheduler doc:name="{name}">',
                f'  <scheduling-strategy><fixed-frequency frequency="{interval}" timeUnit="{unit}"/></scheduling-strategy>',
                "</scheduler>",
            ]
        if kind == NodeKind.CALLABLE_INPUT:
            queue_name = cfg.get("callableName", self._safe_name(node.name or "callable"))
            return [f'<vm:listener config-ref="{names.vm_config}" queueName="{queue_name}" doc:name="{name}"/>']

        # OUTPUT nodes
        if kind == NodeKind.MQ_OUTPUT:
            queue = cfg.get("queueName", "${ibmmq.queue.output}")
            txn = cfg.get("transactionMode", "None")
            txn_action = self._kb.get_transaction_action(txn)
            return [
                f'<ibm-mq:publish config-ref="{names.ibm_mq_config}" destination="{queue}" '
                f'transactionalAction="{txn_action}" doc:name="{name}"/>'
            ]
        if kind == NodeKind.JMS_OUTPUT:
            dest = cfg.get("destination", "${jms.destination}")
            return [f'<jms:publish config-ref="{names.jms_config}" destination="{dest}" doc:name="{name}"/>']
        if kind == NodeKind.HTTP_REQUEST:
            method = cfg.get("httpMethod", "POST")
            path = cfg.get("path", "/")
            timeout = cfg.get("timeout", "30000")
            return [
                f'<http:request config-ref="{names.http_request_config}" method="{method}" '
                f'path="{path}" responseTimeout="{timeout}" doc:name="{name}"/>'
            ]
        if kind == NodeKind.HTTP_REPLY:
            return [f'<set-payload value="#[payload]" mimeType="application/json" doc:name="{name}"/>']
        if kind == NodeKind.SOAP_REQUEST:
            operation = cfg.get("operation", "process")
            return [f'<wsc:consume config-ref="{names.wsc_config}" operation="{operation}" doc:name="{name}"/>']
        if kind == NodeKind.FILE_OUTPUT:
            output_dir = cfg.get("outputDirectory", "${file.outputDir}")
            return [f'<file:write config-ref="{names.file_config}" path="{output_dir}/#[vars.fileName default \'output.xml\']" doc:name="{name}"/>']
        if kind == NodeKind.CALLABLE_REPLY:
            queue_name = cfg.get("callableName", self._safe_name(node.name or "callable"))
            return [f'<vm:publish config-ref="{names.vm_config}" queueName="{queue_name}" doc:name="{name}"/>']

        # TRANSFORMATION nodes
        if kind in (NodeKind.JAVA_COMPUTE, NodeKind.MAPPING, NodeKind.XSL_TRANSFORM):
            dwl_name = self._safe_name(node.name or "transform")
            if kind == NodeKind.JAVA_COMPUTE:
                java_class = cfg.get("javaClass", "com.example.MigrationTransform")
                return [
                    f'<!-- JavaCompute {name}: manual review required -->',
                    f'<!-- Original class: {java_class} -->',
                    f'<java:invoke-static class="{java_class}" method="evaluate(MuleEventContext)" doc:name="{name}">',
                    f'  <!-- TODO: Refactor {java_class} to use MuleEventContext instead of MbMessageAssembly -->',
                    "</java:invoke-static>",
                ]
            return [
                f'<ee:transform doc:name="{name}">',
                "  <ee:message>",
                f'    <ee:set-payload resource="classpath:dwl/{dwl_name}.dwl"/>',
                "  </ee:message>",
                "</ee:transform>",
            ]
        if kind == NodeKind.RESET_CONTENT_DESCRIPTOR:
            domain = cfg.get("messageDomain", "JSON")
            mime = "application/xml" if domain.upper() in ("XMLNSC", "XMLNS", "MRM") else "application/json"
            return [f'<set-variable variableName="contentType" value="{mime}" doc:name="{name}"/>']

        # ROUTING nodes
        if kind == NodeKind.FILTER:
            condition = cfg.get("filterExpression", "payload != null")
            dw_cond = esql_to_dw_simple(condition)
            return [
                f'<choice doc:name="{name}">',
                f'  <when expression="#[{dw_cond}]">',
                "  </when>",
                "  <otherwise>",
                '    <logger level="WARN" message="Filtered out" doc:name="Filtered"/>',
                "  </otherwise>",
                "</choice>",
            ]
        if kind == NodeKind.ROUTE:
            return self._route_component(node, cfg, name)
        if kind == NodeKind.ROUTE_TO_LABEL:
            label = cfg.get("labelName", self._safe_name(node.name or "label"))
            return [f'<flow-ref name="{label}" doc:name="{name}"/>']
        if kind == NodeKind.LABEL:
            return [f'<!-- Label: {name} -->']
        if kind in (NodeKind.AGGREGATE_CONTROL, NodeKind.AGGREGATE_REQUEST, NodeKind.AGGREGATE_REPLY):
            return self._scatter_gather(node, flow, project)
        if kind == NodeKind.COLLECTOR:
            timeout = cfg.get("timeout", "30000")
            return [
                f'<scatter-gather timeout="{timeout}" doc:name="{name}">',
                "  <!-- TODO: Add parallel routes based on IIB collector branches -->",
                "</scatter-gather>",
            ]

        # ERROR nodes
        if kind == NodeKind.THROW:
            exc_name = cfg.get("exceptionName", "APP:ERROR")
            msg = cfg.get("message", "Error from IIB Throw node")
            return [f'<raise-error type="{exc_name}" description="{escape(msg)}" doc:name="{name}"/>']
        if kind == NodeKind.TRY_CATCH:
            return [
                f'<try doc:name="{name}">',
                "  <!-- Original TryCatch body – add components here -->",
                "  <error-handler>",
                '    <on-error-continue type="ANY">',
                '      <logger level="WARN" message="#[error.description]" doc:name="Log Catch"/>',
                "    </on-error-continue>",
                "  </error-handler>",
                "</try>",
            ]
        if kind == NodeKind.TRACE:
            level = cfg.get("traceLevel", "INFO").upper()
            msg = cfg.get("message", "IIB Trace node")
            return [f'<logger level="{level}" message="{escape(msg)}: #[payload]" doc:name="{name}"/>']

        # DATABASE
        if kind == NodeKind.DATABASE:
            sql = cfg.get("sql", "SELECT 1")
            return [
                f'<db:select config-ref="{names.db_config}" doc:name="{name}">',
                f"  <db:sql>{escape(sql)}</db:sql>",
                "</db:select>",
            ]

        # SECURITY
        if kind == NodeKind.SECURITY_PEP:
            return [
                f'<!-- SecurityPEP {name}: implement via API Gateway policy or validation module -->',
                f'<validation:validate-not-null value="#[attributes.headers.Authorization]" doc:name="{name}"/>',
            ]

        # Generic fallback
        mule_eq = self._kb.get_mule_equivalent(kind.value)
        return [f'<!-- {kind.value} → {mule_eq} (review needed) -->',
                f'<logger level="DEBUG" message="Node: {escape(name)}" doc:name="{name}"/>']

    # ------------------------------------------------------------------
    # Pattern renderer
    # ------------------------------------------------------------------
    def _render_pattern(self, pattern: str, node: Node, cfg: dict, name: str, project: MigrationProject) -> list[str]:
        """Fill placeholders in a knowledge-base pattern template."""
        result = pattern.strip()
        config_ref = cfg.get("config_ref") or self._project_config_ref(project, node.kind) or self._kb.get_mule_config_ref(node.kind.value) or "config"
        substitutions = {
            "{name}": name,
            "{config}": config_ref,
            "{queueName}": cfg.get("queueName", "${ibmmq.queue}"),
            "{destination}": cfg.get("destination", "${jms.destination}"),
            "{path}": cfg.get("path", "/"),
            "{methods}": cfg.get("httpMethodRestriction", "GET,POST,PUT,DELETE"),
            "{method}": cfg.get("httpMethod", "POST"),
            "{operation}": cfg.get("operation", "process"),
            "{inputDirectory}": cfg.get("inputDirectory", "${file.workingDir}"),
            "{outputDirectory}": cfg.get("outputDirectory", "${file.outputDir}"),
            "{interval}": str(cfg.get("interval", "1000")),
            "{intervalUnit}": cfg.get("intervalUnit", "MILLISECONDS"),
            "{level}": cfg.get("traceLevel", "INFO"),
            "{message}": escape(cfg.get("message", "Log")),
            "{errorCode}": cfg.get("exceptionName", "APP:ERROR"),
            "{callableName}": cfg.get("callableName", name),
            "{condition}": esql_to_dw_simple(cfg.get("filterExpression", "payload != null")),
            "{sql}": escape(cfg.get("sql", "SELECT 1")),
        }
        for placeholder, value in substitutions.items():
            result = result.replace(placeholder, str(value))
        return result.split("\n")

    def _project_config_ref(self, project: MigrationProject, kind: NodeKind) -> str | None:
        names = MuleNames(project)
        config_refs = {
            NodeKind.MQ_INPUT: names.ibm_mq_config,
            NodeKind.MQ_OUTPUT: names.ibm_mq_config,
            NodeKind.MQ_GET: names.ibm_mq_config,
            NodeKind.JMS_INPUT: names.jms_config,
            NodeKind.JMS_OUTPUT: names.jms_config,
            NodeKind.HTTP_INPUT: names.http_listener_config,
            NodeKind.HTTP_REQUEST: names.http_request_config,
            NodeKind.SOAP_INPUT: names.soapkit_config,
            NodeKind.SOAP_REQUEST: names.wsc_config,
            NodeKind.FILE_INPUT: names.file_config,
            NodeKind.FILE_OUTPUT: names.file_config,
            NodeKind.DATABASE: names.db_config,
            NodeKind.CALLABLE_INPUT: names.vm_config,
            NodeKind.CALLABLE_REPLY: names.vm_config,
        }
        return config_refs.get(kind)

    # ------------------------------------------------------------------
    # Route component
    # ------------------------------------------------------------------
    def _route_component(self, node: Node, cfg: dict, name: str) -> list[str]:
        lines = [f'<choice doc:name="{name}">']
        routes = cfg.get("routes", [])
        for i, route in enumerate(routes):
            expr = esql_to_dw_simple(route.get("expression", "true"))
            lines.append(f'  <when expression="#[{expr}]">')
            target = route.get("target", "")
            if target:
                lines.append(f'    <flow-ref name="{self._safe_name(target)}"/>')
            lines.append("  </when>")
        lines.append("  <otherwise>")
        lines.append('    <logger level="DEBUG" message="No route matched" doc:name="Default Route"/>')
        lines.append("  </otherwise>")
        lines.append("</choice>")
        return lines

    # ------------------------------------------------------------------
    # Scatter-gather
    # ------------------------------------------------------------------
    def _scatter_gather(self, node: Node, flow: Flow, project: MigrationProject) -> list[str]:
        cfg = node.configuration or {}
        timeout = cfg.get("timeout", "30000")
        max_conc = cfg.get("maxConcurrency", "0")
        agg_name = node.name or "Aggregate"
        lines = [f'<scatter-gather timeout="{timeout}" maxConcurrency="{max_conc}" doc:name="{agg_name}">']
        # Find connected branches
        node_by_id = {item.id: item for item in flow.nodes or []}
        branches = [c for c in flow.connections if c.source_node == node.id]
        if branches:
            for branch in branches:
                target = node_by_id.get(branch.target_node)
                target_name = self._safe_name(target.name if target else branch.target_node)
                lines.append("  <route>")
                lines.append(f'    <flow-ref name="{target_name}" doc:name="Branch"/>')
                lines.append("  </route>")
        else:
            lines.append("  <route><!-- Route 1 --></route>")
            lines.append("  <route><!-- Route 2 --></route>")
        lines.append("</scatter-gather>")
        return lines

    # ------------------------------------------------------------------
    # Topological ordering
    # ------------------------------------------------------------------
    def _topological_nodes(self, flow: Flow, node_ids: set[str] | None = None) -> list[Node]:
        flow_nodes = [node for node in (flow.nodes or []) if node_ids is None or node.id in node_ids]
        selected_ids = {node.id for node in flow_nodes}
        if not flow.connections:
            return flow_nodes
        node_map = {n.id: n for n in flow_nodes}
        adj: dict[str, list[str]] = defaultdict(list)
        in_degree: dict[str, int] = {n: 0 for n in node_map}
        for conn in flow.connections:
            src, tgt = conn.source_node, conn.target_node
            if src in node_map and tgt in node_map and (node_ids is None or {src, tgt}.issubset(selected_ids)):
                adj[src].append(tgt)
                in_degree[tgt] = in_degree.get(tgt, 0) + 1
        queue = deque([n for n in node_map if in_degree.get(n, 0) == 0])
        ordered: list[Node] = []
        while queue:
            name = queue.popleft()
            if name in node_map:
                ordered.append(node_map[name])
            for neighbor in adj.get(name, []):
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)
        # Append any remaining nodes not in topology
        visited = {n.id for n in ordered}
        for n in flow_nodes:
            if n.id not in visited:
                ordered.append(n)
        return ordered

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _safe_name(name: str) -> str:
        return re.sub(r"[^a-zA-Z0-9_\-]", "_", str(name))

    def _is_source_node(self, node: Node) -> bool:
        return node.kind in {
            NodeKind.MQ_INPUT,
            NodeKind.JMS_INPUT,
            NodeKind.HTTP_INPUT,
            NodeKind.SOAP_INPUT,
            NodeKind.FILE_INPUT,
            NodeKind.TCPIP_SERVER_INPUT,
            NodeKind.TCPIP_CLIENT_INPUT,
            NodeKind.CALLABLE_INPUT,
            NodeKind.TIMEOUT_NOTIFICATION,
        }

    def _is_error_terminal(self, terminal: str) -> bool:
        return self._terminal_role(terminal) in {"catch", "failure", "error"}

    @staticmethod
    def _terminal_role(terminal: str) -> str:
        return (terminal or "").rsplit(".", 1)[-1].lower()
