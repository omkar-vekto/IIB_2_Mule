"""Enrich ConversionPlans with Java migration intelligence."""
from __future__ import annotations

from migration.iib.engines.migration_context import MigrationContext
from migration.iib.ir.iib_ir_models import JavaAsset, Node, NodeKind
from migration.iib.java.java_migration_analyzer import JavaMigrationAnalyzer
from migration.iib.java.java_migration_models import JavaMigrationAnalysis
from migration.iib.knowledge.models.conversion_plan import (
    ConversionPlan,
    ManualAction,
    PlannedDependency,
    ValidationTask,
)


def find_java_asset(context: MigrationContext, java_class: str) -> JavaAsset | None:
    for asset in context.project.java_assets:
        fqcn = f"{asset.package}.{asset.classes[0]}" if asset.package and asset.classes else ""
        simple = asset.classes[0] if asset.classes else ""
        if java_class in {fqcn, simple, java_class.rsplit(".", 1)[-1]}:
            return asset
        if asset.source_file and java_class.replace(".", "/") in asset.source_file.replace("\\", "/"):
            return asset
    return None


def analyze_java_node(node: Node, context: MigrationContext) -> JavaMigrationAnalysis:
    analyzer = JavaMigrationAnalyzer(context.registry.java_apis if context.registry else None)
    java_class = str((node.configuration or {}).get("javaClass", ""))
    asset = find_java_asset(context, java_class)
    if asset:
        return analyzer.analyze_asset(asset, java_class=java_class)
    if java_class:
        return analyzer.analyze_class_name(java_class)
    return JavaMigrationAnalysis(class_name=node.name or "JavaCompute", confidence=0.5, requires_manual_review=True)


def enrich_java_conversion_plan(
    plan: ConversionPlan,
    node: Node,
    context: MigrationContext,
) -> ConversionPlan:
    """Attach Java migration analysis, helper plans, and validation to a ConversionPlan."""
    if node.kind != NodeKind.JAVA_COMPUTE:
        return plan

    analysis = analyze_java_node(node, context)
    plan.metadata["java_migration"] = analysis.model_dump()
    plan.metadata["java_strategy"] = analysis.overall_strategy
    plan.confidence = min(plan.confidence, analysis.confidence) if plan.confidence else analysis.confidence

    if plan.processors:
        processor = plan.processors[0]
        processor.confidence = analysis.confidence
        processor.metadata["java_migration"] = analysis.model_dump()
        processor.metadata["java_strategy"] = analysis.overall_strategy
        if analysis.helper_plans:
            processor.metadata["helper_class_plans"] = [item.model_dump() for item in analysis.helper_plans]
            helper = analysis.helper_plans[0]
            if helper.mule_invocation.get("processor_type"):
                processor.processor_type = str(helper.mule_invocation["processor_type"])
            if helper.mule_invocation.get("class"):
                processor.metadata["java_class"] = helper.mule_invocation["class"]
            if helper.mule_invocation.get("method"):
                processor.metadata["java_method"] = helper.mule_invocation["method"]
        processor.reason = f"Java migration strategy: {analysis.overall_strategy}"
        processor.evidence = "; ".join(decision.evidence for decision in analysis.decisions[:3])

    for dep in analysis.dependencies:
        if dep.group_id and dep.artifact_id:
            plan.add_dependency(
                PlannedDependency(
                    group_id=dep.group_id,
                    artifact_id=dep.artifact_id,
                    version="${mule.maven.plugin.version}",
                    classifier="mule-plugin",
                    dedupe_key=dep.dependency_key,
                    reason=dep.reason,
                )
            )

    for issue in analysis.validation_issues:
        rule_id, severity = (issue.split(":", 1) + ["warning"])[:2]
        if severity not in {"info", "warning", "error"}:
            severity = "warning"
        plan.add_validation_task(
            ValidationTask(
                task_id=f"java:{rule_id}:{node.id or node.name}",
                scope="java",
                rule=rule_id,
                severity=severity,
                message=issue,
                artifact_ref=node.id or node.name,
            )
        )

    if analysis.requires_manual_review:
        plan.add_review_item(
            item_id=f"{node.id or node.name}:java_migration",
            title="Java migration review",
            reason=f"Strategy '{analysis.overall_strategy}' requires review",
            confidence=analysis.confidence,
            artifact_ref=node.id or node.name,
            evidence=",".join(usage.api_name for usage in analysis.api_usages[:5]),
        )

    for helper in analysis.helper_plans:
        if helper.manual_review_required:
            plan.add_manual_action(
                ManualAction(
                    action_id=f"{node.id or node.name}:helper:{helper.class_name}",
                    title=f"Review helper class plan {helper.class_name}",
                    description=helper.reason or f"Planned helper {helper.package}.{helper.class_name}",
                    priority="high" if analysis.api_usages else "medium",
                    artifact_ref=node.id or node.name,
                )
            )

    return plan
