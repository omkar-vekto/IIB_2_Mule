"""Enrich ComputeOperationGraph with ESQL semantic analysis."""
from __future__ import annotations

from migration.iib.ir.iib_ir_models import ComputeOperationGraph, ComputeSemanticOperation, ESQLStatement
from migration.iib.knowledge.message_tree_registry import MessageTreeRegistry
from migration.iib.semantic.esql_semantic_models import ESQLSemanticAnalysis
from migration.iib.semantic.message_tree_plan_enricher import enrich_graph_message_trees
from migration.iib.semantic.semantic_analyzer import ESQLSemanticAnalyzer


def _statement_indices(operation: ComputeSemanticOperation) -> list[int]:
    indices = operation.metadata.get("statement_indices")
    if isinstance(indices, list) and indices:
        return [int(value) for value in indices]
    return [operation.source_index]


def _stmt_ref(index: int) -> str:
    return f"stmt_{index}"


def enrich_operation_graph(
    graph: ComputeOperationGraph,
    statements: list[ESQLStatement],
    *,
    module_name: str = "",
    routine_name: str = "",
    message_tree_registry: MessageTreeRegistry | None = None,
) -> ComputeOperationGraph:
    """Run semantic analysis and attach read/write/side-effect metadata to operations."""
    analyzer = ESQLSemanticAnalyzer()
    semantic = analyzer.analyze(statements, module_name=module_name, routine_name=routine_name)

    enriched_ops: list[ComputeSemanticOperation] = []
    for operation in graph.operations:
        indices = _statement_indices(operation)
        read_set = semantic.merged_reads(indices)
        write_set = semantic.merged_writes(indices)
        side_effects = semantic.merged_side_effects(indices)
        referenced: list[str] = []
        control_deps: list[str] = []
        data_deps: list[str] = []
        unresolved: list[str] = []

        for index in indices:
            item = semantic.for_index(index)
            if not item:
                continue
            referenced.extend(item.referenced_symbols)
            unresolved.extend(item.unresolved_references)
            for pred in item.control_predecessors:
                control_deps.append(_stmt_ref(pred))
            for dep in item.data_dependencies:
                data_deps.append(_stmt_ref(dep))

        confidence = operation.confidence
        evidence_parts = [operation.evidence] if operation.evidence else []
        if read_set:
            evidence_parts.append(f"reads={','.join(read_set[:5])}")
        if write_set:
            evidence_parts.append(f"writes={','.join(write_set[:5])}")
        if side_effects:
            evidence_parts.append(f"effects={','.join(side_effects)}")

        enriched_ops.append(
            operation.model_copy(
                update={
                    "source_ast_refs": [_stmt_ref(index) for index in indices],
                    "referenced_symbols": sorted(set(referenced)),
                    "read_set": read_set,
                    "write_set": write_set,
                    "control_dependencies": sorted(set(control_deps)),
                    "data_dependencies": sorted(set(data_deps)),
                    "side_effects": side_effects,
                    "confidence": confidence,
                    "evidence": "; ".join(part for part in evidence_parts if part),
                }
            )
        )

    graph.operations = enriched_ops
    graph.unresolved_references = semantic.unresolved_references
    graph.semantic_summary = {
        "statement_count": semantic.metadata.get("statement_count", 0),
        "symbol_count": len(semantic.symbols),
        "dead_code_indices": semantic.dead_code_indices,
        "unresolved_count": len(semantic.unresolved_references),
    }
    return enrich_graph_message_trees(graph, message_tree_registry)
