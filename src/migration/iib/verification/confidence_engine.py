"""Multi-level confidence rollup with reasons and risk factors."""
from __future__ import annotations

from migration.iib.ir.iib_ir_models import MigrationProject, Node
from migration.iib.verification.verification_models import ConfidenceBreakdown, FlowReview, NodeReview


class ConfidenceEngine:
  """Compute confidence at processor, node, flow, and project levels."""

  def node_confidence(self, node: Node, flow_name: str) -> ConfidenceBreakdown:
    scores: list[float] = []
    reasons: list[str] = []
    risks: list[str] = []
    evidence_ids: list[str] = []
    manual = False

    if node.conversion_plan:
      scores.append(node.conversion_plan.confidence)
      reasons.append("ConversionPlan confidence")
      if node.conversion_plan.review_items:
        manual = True
        risks.append("conversion_plan_review_items")
      if node.conversion_plan.validation_tasks:
        errors = [t for t in node.conversion_plan.validation_tasks if t.severity == "error"]
        if errors:
          risks.append("validation_errors")
          scores.append(0.5)

    if node.compute_graph:
      scores.append(node.compute_graph.confidence)
      reasons.append("Compute operation graph confidence")
      if node.compute_graph.mixed_logic:
        risks.append("mixed_logic")
      if node.compute_graph.unresolved_references:
        risks.append("unresolved_esql_references")
        manual = True

    score = min(scores) if scores else 0.75
    return ConfidenceBreakdown(
      score=round(score, 3),
      reason="; ".join(reasons) or f"Default confidence for {node.kind.value}",
      evidence_ids=evidence_ids,
      risk_factors=sorted(set(risks)),
      manual_review_required=manual,
    )

  def flow_confidence(self, flow_review: FlowReview) -> ConfidenceBreakdown:
    if not flow_review.node_reviews:
      return ConfidenceBreakdown(score=1.0, reason="Empty flow")
    scores = [nr.confidence.score for nr in flow_review.node_reviews]
    risks = [r for nr in flow_review.node_reviews for r in nr.confidence.risk_factors]
    manual = any(nr.confidence.manual_review_required for nr in flow_review.node_reviews)
    return ConfidenceBreakdown(
      score=round(sum(scores) / len(scores), 3),
      reason=f"Average of {len(scores)} node confidence scores",
      risk_factors=sorted(set(risks)),
      manual_review_required=manual,
    )

  def project_confidence(self, project: MigrationProject, node_reviews: list[NodeReview]) -> ConfidenceBreakdown:
    scores: list[float] = []
    risks: list[str] = []
    manual = False

    if node_reviews:
      scores.extend(nr.confidence.score for nr in node_reviews)
      risks.extend(r for nr in node_reviews for r in nr.confidence.risk_factors)

    if project.project_migration_plan:
      scores.append(project.project_migration_plan.confidence)
      for risk in project.project_migration_plan.risks:
        if risk.severity in {"high", "critical"}:
          risks.append(risk.category)
          manual = True

    schema = project.metadata.get("schema_migration", {})
    if schema.get("confidence"):
      scores.append(float(schema["confidence"]))
    if schema.get("requires_manual_review"):
      manual = True
      risks.append("schema_manual_review")

    intel = project.metadata.get("project_intelligence", {})
    if intel.get("confidence"):
      scores.append(float(intel["confidence"]))

    score = round(sum(scores) / len(scores), 3) if scores else 0.75
    return ConfidenceBreakdown(
      score=score,
      reason="Weighted average across nodes, project plan, and schema migration",
      risk_factors=sorted(set(risks)),
      manual_review_required=manual,
    )
