"""Enrich operation graphs and conversion plans with message tree semantics."""
from __future__ import annotations

from typing import Any

from migration.iib.ir.iib_ir_models import ComputeOperationGraph, ComputeSemanticOperation
from migration.iib.knowledge.message_tree_registry import MessageTreeRegistry
from migration.iib.knowledge.models.conversion_plan import ConversionPlan, PlannedProcessor, ValidationTask
from migration.iib.semantic.message_tree_enricher import MessageTreeValidator
from migration.iib.semantic.message_tree_models import MessageTreeOperationSummary


def _tree_paths(registry: MessageTreeRegistry, refs: list[str]) -> list[str]:
    return sorted({ref for ref in refs if registry.parse_path(ref) is not None})


def enrich_graph_message_trees(
    graph: ComputeOperationGraph,
    registry: MessageTreeRegistry | None = None,
) -> ComputeOperationGraph:
    """Attach message tree semantics to each operation in the graph."""
    tree_registry = registry or MessageTreeRegistry()
    validator = MessageTreeValidator(tree_registry)
    graph_summary = MessageTreeOperationSummary()

    enriched_ops: list[ComputeSemanticOperation] = []
    for operation in graph.operations:
        reads = _tree_paths(tree_registry, operation.read_set)
        writes = _tree_paths(tree_registry, operation.write_set)
        tree_refs: list[dict[str, Any]] = []
        op_summary = MessageTreeOperationSummary()

        for path in reads:
            ref = validator.enrich_reference(path, "read")
            tree_refs.append(ref.to_dict())
            op_summary.absorb(ref)
            graph_summary.absorb(ref)
        for path in writes:
            ref = validator.enrich_reference(path, "write")
            tree_refs.append(ref.to_dict())
            op_summary.absorb(ref)
            graph_summary.absorb(ref)

        validation_issues = validator.validate_paths(reads, writes)
        op_summary.validation_issues = sorted(set(op_summary.validation_issues + validation_issues))

        enriched_ops.append(
            operation.model_copy(
                update={
                    "tree_semantics": tree_refs,
                    "message_tree_summary": op_summary.model_dump(),
                }
            )
        )

    graph.operations = enriched_ops
    graph.message_tree_summary = graph_summary.model_dump()
    return graph


def enrich_conversion_plan_message_trees(
    plan: ConversionPlan,
    operations: list[ComputeSemanticOperation],
    *,
    artifact_ref: str = "",
) -> ConversionPlan:
    """Propagate message tree semantics from compute operations into ConversionPlan."""
    if not operations:
        return plan

    aggregate = MessageTreeOperationSummary()
    for operation in operations:
        summary = operation.message_tree_summary or {}
        if summary:
            for key in ("payload_reads", "payload_writes", "variable_reads", "variable_writes"):
                for value in summary.get(key, []):
                    if value not in getattr(aggregate, key):
                        getattr(aggregate, key).append(value)
            if summary.get("has_payload_effect"):
                aggregate.has_payload_effect = True
            if summary.get("has_transport_effect"):
                aggregate.has_transport_effect = True
            for mime in summary.get("output_mime_types", []):
                if mime not in aggregate.output_mime_types:
                    aggregate.output_mime_types.append(mime)
            for issue in summary.get("validation_issues", []):
                if issue not in aggregate.validation_issues:
                    aggregate.validation_issues.append(issue)

        for processor in plan.processors:
            if operation.operation_id in processor.source_operation_ids:
                processor.metadata["message_tree"] = operation.message_tree_summary
                processor.metadata["tree_semantics"] = operation.tree_semantics
                if summary.get("output_mime_types"):
                    processor.metadata["output_mime_types"] = summary["output_mime_types"]
                if summary.get("has_payload_effect"):
                    processor.metadata["payload_effect"] = True
                if summary.get("has_transport_effect"):
                    processor.metadata["transport_effect"] = True

    plan.metadata["message_tree_summary"] = aggregate.model_dump()
    if aggregate.output_mime_types:
        plan.metadata["output_mime_types"] = aggregate.output_mime_types

    for issue in aggregate.validation_issues:
        if ":" in issue:
            rule_id, severity = issue.rsplit(":", 1)
        else:
            rule_id, severity = issue, "warning"
        if severity not in {"info", "warning", "error"}:
            severity = "warning"
        task_id = f"message_tree:{rule_id}:{artifact_ref or plan.plan_id}"
        if any(task.task_id == task_id for task in plan.validation_tasks):
            continue
        plan.add_validation_task(
            ValidationTask(
                task_id=task_id,
                scope="message_tree",
                rule=rule_id,
                severity=severity,
                message=issue,
                artifact_ref=artifact_ref or plan.source_artifact_id,
            )
        )
        if severity == "error" or "unsafe" in rule_id or rule_id in {"unknown_domain", "unsupported_tree"}:
            plan.add_warning(
                code=f"MESSAGE_TREE_{rule_id.upper()}",
                message=issue,
                severity="error" if severity == "error" else "warning",
                artifact_ref=artifact_ref or plan.source_artifact_id,
            )

    return plan
