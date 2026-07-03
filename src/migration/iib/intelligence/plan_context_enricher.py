"""Attach project-level context to node ConversionPlans."""
from __future__ import annotations

from migration.iib.intelligence.artifact_inventory import _aid
from migration.iib.intelligence.project_graph_models import ArtifactKind, ProjectGraph, ProjectMigrationPlan
from migration.iib.ir.iib_ir_models import MigrationProject, Node, NodeKind


def enrich_conversion_plans_with_project_context(project: MigrationProject) -> MigrationProject:
    """Add project context metadata to existing ConversionPlans without changing their structure."""
    graph = project.project_graph
    plan = project.project_migration_plan
    if not graph or not plan:
        return project

    for flow in [*project.flows, *project.subflows]:
        for node in flow.nodes:
            if not node.conversion_plan:
                continue
            context = _node_context(node, flow.name, graph, plan)
            node.conversion_plan.metadata["project_context"] = context
            if plan.risks:
                node.conversion_plan.metadata["project_warnings"] = [
                    risk.message for risk in plan.risks if _node_in_risk(node, flow.name, risk.artifact_refs)
                ][:5]
            if plan.phases:
                node.conversion_plan.metadata["migration_phase"] = _node_phase(node, flow.name, graph, plan)
            _attach_shared_dependencies(node, graph, plan, context)
    return project


def _node_context(node: Node, flow_name: str, graph: ProjectGraph, plan: ProjectMigrationPlan) -> dict:
    node_key = _aid(ArtifactKind.NODE.value, f"{flow_name}.{node.name}")
    deps = [
        graph.artifact(target).name
        for target in graph.dependencies_of(node_key)
        if graph.artifact(target)
    ]
    return {
        "flow": flow_name,
        "shared_assets": [item.name for item in plan.shared_assets[:10]],
        "critical_assets": plan.critical_assets[:10],
        "migration_order_hint": plan.migration_order[:20],
        "dependencies": deps,
        "project_confidence": plan.confidence,
    }


def _node_in_risk(node: Node, flow_name: str, refs: list[str]) -> bool:
    node_ref = _aid(ArtifactKind.NODE.value, f"{flow_name}.{node.name}")
    return node_ref in refs or node.id in refs or node.name in refs


def _node_phase(node: Node, flow_name: str, graph: ProjectGraph, plan: ProjectMigrationPlan) -> str:
    node_id = _aid(ArtifactKind.NODE.value, f"{flow_name}.{node.name}")
    for phase in plan.phases:
        if node_id in phase.artifact_ids:
            return phase.phase_id
    return plan.phases[-1].phase_id if plan.phases else "phase_unknown"


def _attach_shared_dependencies(node: Node, graph: ProjectGraph, plan: ProjectMigrationPlan, context: dict) -> None:
    if node.kind == NodeKind.COMPUTE and node.configuration.get("esqlModule"):
        module = str(node.configuration["esqlModule"])
        for shared in plan.shared_assets:
            if shared.name == module:
                context["shared_esql_module"] = module
                context["mule_recommendation"] = shared.mule_recommendation
    if node.kind == NodeKind.JAVA_COMPUTE:
        java_class = str((node.configuration or {}).get("javaClass", ""))
        for shared in plan.shared_assets:
            if shared.kind == "java" and shared.name in java_class:
                context["shared_java_class"] = shared.name
                context["mule_recommendation"] = shared.mule_recommendation
