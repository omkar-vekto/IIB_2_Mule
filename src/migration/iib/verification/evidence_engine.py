"""Evidence chain builder — source → IR → semantic → plan → validation."""
from __future__ import annotations

from migration.iib.ir.iib_ir_models import Node
from migration.iib.knowledge.models.conversion_plan import ConversionPlan
from migration.iib.verification.verification_models import Evidence


class EvidenceEngine:
    """Build deterministic evidence chains for reviewers."""

    def __init__(self) -> None:
        self._counter = 0
        self._index: dict[str, Evidence] = {}

    @property
    def index(self) -> dict[str, Evidence]:
        return dict(self._index)

    def reset(self) -> None:
        self._counter = 0
        self._index = {}

    def add(
        self,
        stage: str,
        artifact_ref: str,
        description: str,
        *,
        source_text: str = "",
        target_text: str = "",
        metadata: dict | None = None,
    ) -> Evidence:
        self._counter += 1
        evidence = Evidence(
            evidence_id=f"ev_{self._counter:04d}",
            stage=stage,
            artifact_ref=artifact_ref,
            description=description,
            source_text=source_text[:500],
            target_text=target_text[:500],
            metadata=metadata or {},
        )
        self._index[evidence.evidence_id] = evidence
        return evidence

    def chain_node(self, node: Node, flow_name: str, plan: ConversionPlan | None) -> list[Evidence]:
        chain: list[Evidence] = []
        ref = f"{flow_name}/{node.name}"
        chain.append(
            self.add(
                "source",
                ref,
                f"IIB node {node.kind.value}",
                source_text=node.source_file or "",
                metadata={"kind": node.kind.value, "configuration_keys": list((node.configuration or {}).keys())},
            )
        )
        if node.compute_graph:
            for op in node.compute_graph.operations[:5]:
                chain.append(
                    self.add(
                        "semantic",
                        ref,
                        f"Compute operation {op.statement_kind} → {op.processor_type}",
                        source_text=op.source_text[:200],
                        target_text=op.processor_type,
                        metadata={"confidence": op.confidence, "reason": op.reason, "evidence": op.evidence},
                    )
                )
        if plan:
            for proc in plan.processors[:5]:
                chain.append(
                    self.add(
                        "plan",
                        ref,
                        f"Planned processor {proc.processor_type}",
                        target_text=proc.processor_type,
                        metadata={"confidence": proc.confidence, "reason": proc.reason},
                    )
                )
            for task in plan.validation_tasks[:5]:
                chain.append(
                    self.add(
                        "validation",
                        ref,
                        f"Validation task {task.rule}: {task.message}",
                        metadata={"scope": task.scope, "severity": task.severity},
                    )
                )
        return chain
