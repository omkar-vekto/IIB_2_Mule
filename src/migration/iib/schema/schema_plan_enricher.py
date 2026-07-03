"""Enrich ConversionPlans with schema and API migration metadata."""
from __future__ import annotations

from migration.iib.engines.migration_context import MigrationContext
from migration.iib.ir.iib_ir_models import Node, NodeKind
from migration.iib.knowledge.models.conversion_plan import ConversionPlan, ValidationTask
from migration.iib.schema.schema_migration_engine import SchemaMigrationEngine


def enrich_schema_conversion_plan(
    plan: ConversionPlan,
    node: Node,
    context: MigrationContext,
) -> ConversionPlan:
    """Attach WSDL/XSD references and generated API assets to a node ConversionPlan."""
    migration = context.project.metadata.get("schema_migration")
    if not migration:
        migration = SchemaMigrationEngine().migrate(context.project).model_dump()
        context.project.metadata["schema_migration"] = migration

    wsdl_file = str((node.configuration or {}).get("wsdlFile", ""))
    if node.kind in {NodeKind.SOAP_INPUT, NodeKind.SOAP_REQUEST}:
        plan.metadata["wsdl_file"] = wsdl_file
        plan.metadata["soap_role"] = "provider" if node.kind == NodeKind.SOAP_INPUT else "consumer"
        matched = _match_wsdl_plan(migration.get("wsdl_plans", {}), wsdl_file, node.name)
        if matched:
            plan.metadata["wsdl_plan"] = matched
            plan.confidence = min(plan.confidence or 1.0, matched.get("confidence", 0.85))
            for proc in matched.get("processors", []):
                plan.metadata.setdefault("wsdl_operations", []).append(proc.get("name"))
            for cfg in matched.get("global_configurations", []):
                plan.metadata.setdefault("api_global_configs", []).append(cfg)
        else:
            plan.add_validation_task(
                ValidationTask(
                    task_id=f"schema:orphan_wsdl:{node.id or node.name}",
                    scope="schema",
                    rule="orphan_wsdl",
                    severity="warning",
                    message=f"SOAP node references WSDL '{wsdl_file}' with no matching service analysis",
                    artifact_ref=node.id or node.name,
                )
            )

    shared_schemas = [
        doc for doc in migration.get("schema_analyses", []) if doc.get("shared")
    ]
    if shared_schemas:
        plan.metadata["shared_schemas"] = [doc.get("name") for doc in shared_schemas]
        plan.metadata["raml_library"] = migration.get("raml_artifacts", {}).get(
            "src/main/resources/api/library.raml"
        )

    raml_artifacts = migration.get("raml_artifacts", {})
    if raml_artifacts:
        plan.metadata["generated_raml"] = list(raml_artifacts.keys())

    for issue in migration.get("validation_issues", []):
        if issue.startswith("wsdl:") or issue.startswith("xsd:"):
            plan.add_validation_task(
                ValidationTask(
                    task_id=f"schema:{node.id or node.name}:{issue}",
                    scope="schema",
                    rule=issue.split(":")[0],
                    severity="warning",
                    message=issue,
                    artifact_ref=node.id or node.name,
                )
            )

    dfdl_mrm = migration.get("dfdl_mrm", [])
    if dfdl_mrm:
        plan.metadata["dfdl_mrm"] = dfdl_mrm
        for item in dfdl_mrm:
            if item.get("requires_manual_review"):
                plan.add_review_item(
                    item_id=f"{node.id or node.name}:{item.get('format_type')}",
                    title=f"{item.get('format_type')} manual migration",
                    reason=item.get("recommendation", "DFDL/MRM requires manual migration"),
                    confidence=item.get("confidence", 0.4),
                    artifact_ref=node.id or node.name,
                )

    return plan


def _match_wsdl_plan(wsdl_plans: dict, wsdl_file: str, node_name: str) -> dict | None:
    if not wsdl_plans:
        return None
    hint = wsdl_file.lower() if wsdl_file else node_name.lower()
    for name, plan in wsdl_plans.items():
        source = str(plan.get("metadata", {}).get("wsdl_analysis", {}).get("source_file", "")).lower()
        if hint and (hint in name.lower() or hint in source):
            return plan
    return next(iter(wsdl_plans.values()), None)


def enrich_conversion_plans_with_schema_context(project) -> None:
    """Attach schema migration summary to all node plans with project context."""
    migration = project.metadata.get("schema_migration")
    if not migration:
        return
    for flow in [*project.flows, *project.subflows]:
        for node in flow.nodes:
            plan = node.conversion_plan
            if not plan:
                continue
            plan.metadata.setdefault("schema_migration_summary", {
                "schema_count": len(migration.get("schema_analyses", [])),
                "wsdl_count": len(migration.get("wsdl_analyses", [])),
                "raml_artifact_count": len(migration.get("raml_artifacts", {})),
                "confidence": migration.get("confidence"),
                "requires_manual_review": migration.get("requires_manual_review"),
            })
