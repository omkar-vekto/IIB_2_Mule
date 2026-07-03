"""Aggregate validation results from existing engines without re-running analysis."""
from __future__ import annotations

from migration.iib.ir.iib_ir_models import MigrationProject, Node, NodeKind
from migration.iib.verification.verification_models import ManualReviewItem


class ValidationAggregator:
    """Collect validation tasks, warnings, and review items from IR metadata and ConversionPlans."""

    def collect_project_issues(self, project: MigrationProject) -> tuple[list[str], list[str], list[ManualReviewItem]]:
        warnings: list[str] = []
        failures: list[str] = []
        manual: list[ManualReviewItem] = []

        for issue in project.metadata.get("parse_errors", []):
            failures.append(f"parse_error:{issue.get('file', '')}:{issue.get('error', '')}")

        intel = project.metadata.get("project_intelligence", {})
        if intel.get("risk_count", 0) > 0:
            warnings.append(f"project_risks:{intel.get('risk_count')}")

        if project.project_migration_plan:
            for issue in project.project_migration_plan.validation_issues:
                if ":error" in issue:
                    failures.append(issue)
                else:
                    warnings.append(issue)
            for risk in project.project_migration_plan.risks:
                msg = f"{risk.category}:{risk.severity}:{risk.message}"
                if risk.severity in {"high", "critical", "error"}:
                    failures.append(msg)
                else:
                    warnings.append(msg)

        schema_migration = project.metadata.get("schema_migration", {})
        for issue in schema_migration.get("validation_issues", []):
            if issue.startswith("broken_import") or "missing_operations" in issue:
                failures.append(f"schema:{issue}")
            else:
                warnings.append(f"schema:{issue}")

        for flow in [*project.flows, *project.subflows]:
            for node in flow.nodes:
                w, f, m = self.collect_node_issues(node, flow.name)
                warnings.extend(w)
                failures.extend(f)
                manual.extend(m)

        return sorted(set(warnings)), sorted(set(failures)), manual

    def collect_node_issues(
        self, node: Node, flow_name: str
    ) -> tuple[list[str], list[str], list[ManualReviewItem]]:
        warnings: list[str] = []
        failures: list[str] = []
        manual: list[ManualReviewItem] = []
        ref = f"{flow_name}/{node.name}"

        plan = node.conversion_plan
        if plan:
            for task in plan.validation_tasks:
                entry = f"{task.scope}:{task.rule}:{task.message}"
                if task.severity == "error":
                    failures.append(entry)
                else:
                    warnings.append(entry)
            for warning in plan.warnings:
                warnings.append(f"{warning.code}:{warning.message}")
            for item in plan.review_items:
                manual.append(
                    ManualReviewItem(
                        item_id=item.item_id,
                        title=item.title,
                        reason=item.reason,
                        priority="high" if item.confidence < 0.7 else "medium",
                        artifact_ref=item.artifact_ref or ref,
                    )
                )
            for action in plan.manual_actions:
                manual.append(
                    ManualReviewItem(
                        item_id=action.action_id,
                        title=action.title,
                        reason=action.description,
                        priority=action.priority,
                        artifact_ref=action.artifact_ref or ref,
                    )
                )

        if node.compute_graph and node.compute_graph.unresolved_references:
            for ref_name in node.compute_graph.unresolved_references:
                warnings.append(f"esql:unresolved_reference:{ref_name}")

        if node.kind == NodeKind.JAVA_COMPUTE:
            java_meta = (plan.metadata.get("java_migration") if plan else None) or {}
            for issue in java_meta.get("validation_issues", []):
                warnings.append(f"java:{issue}")

        return warnings, failures, manual
