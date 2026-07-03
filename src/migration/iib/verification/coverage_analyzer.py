"""Measurable coverage analysis across migration dimensions."""
from __future__ import annotations

from migration.iib.ir.iib_ir_models import MigrationProject, Node, NodeKind
from migration.iib.knowledge.loader import KnowledgeLoader
from migration.iib.semantic.esql_coverage import load_esql_coverage
from migration.iib.verification.verification_models import CoverageSummary


class CoverageAnalyzer:
  """Calculate reproducible coverage metrics from IR and existing engine outputs."""

  def __init__(self) -> None:
    self._kb = KnowledgeLoader()
    self._esql_coverage = load_esql_coverage()

  def analyze(self, project: MigrationProject) -> list[CoverageSummary]:
    return [
      self._node_coverage(project),
      self._flow_coverage(project),
      self._compute_coverage(project),
      self._esql_coverage_summary(project),
      self._java_coverage(project),
      self._schema_coverage(project),
      self._transport_coverage(project),
      self._connector_coverage(project),
      self._api_coverage(project),
      self._project_coverage(project),
    ]

  def _node_coverage(self, project: MigrationProject) -> CoverageSummary:
    nodes = self._all_nodes(project)
    covered = partial = manual = unsupported = 0
    for node in nodes:
      status = self._node_status(node)
      if status == "verified":
        covered += 1
      elif status == "partial":
        partial += 1
      elif status == "manual":
        manual += 1
      else:
        unsupported += 1
    total = len(nodes)
    return CoverageSummary(
      category="nodes",
      total=total,
      covered=covered,
      partial=partial,
      manual=manual,
      unsupported=unsupported,
      percentage=round((covered / total) * 100, 2) if total else 100.0,
    )

  def _flow_coverage(self, project: MigrationProject) -> CoverageSummary:
    flows = [*project.flows, *project.subflows]
    covered = 0
    for flow in flows:
      nodes = flow.nodes
      if nodes and all(self._node_status(n) in {"verified", "partial"} for n in nodes):
        covered += 1
    total = len(flows)
    return CoverageSummary(
      category="flows",
      total=total,
      covered=covered,
      partial=total - covered,
      percentage=round((covered / total) * 100, 2) if total else 100.0,
    )

  def _compute_coverage(self, project: MigrationProject) -> CoverageSummary:
    compute_nodes = [n for n in self._all_nodes(project) if n.kind == NodeKind.COMPUTE]
    covered = sum(1 for n in compute_nodes if n.compute_graph and n.compute_graph.confidence >= 0.85)
    partial = sum(
      1 for n in compute_nodes if n.compute_graph and 0.6 <= n.compute_graph.confidence < 0.85
    )
    manual = len(compute_nodes) - covered - partial
    total = len(compute_nodes)
    return CoverageSummary(
      category="compute",
      total=total,
      covered=covered,
      partial=partial,
      manual=manual,
      percentage=round((covered / total) * 100, 2) if total else 100.0,
    )

  def _esql_coverage_summary(self, project: MigrationProject) -> CoverageSummary:
    stmt_counts = {"supported": 0, "partial": 0, "manual_review": 0, "unsupported": 0}
    statements = self._esql_coverage.get("statements", {})
    for transformation in project.transformations:
      for module in transformation.esql_modules:
        for statement in module.statements:
          kind = (statement.kind or statement.statement_type or "RAW").upper()
          status = statements.get(kind, "unsupported")
          key = status if status in stmt_counts else "unsupported"
          stmt_counts[key] += 1
    total = sum(stmt_counts.values())
    return CoverageSummary(
      category="esql",
      total=total,
      covered=stmt_counts["supported"],
      partial=stmt_counts["partial"],
      manual=stmt_counts["manual_review"],
      unsupported=stmt_counts["unsupported"],
      percentage=round((stmt_counts["supported"] / total) * 100, 2) if total else 100.0,
    )

  def _java_coverage(self, project: MigrationProject) -> CoverageSummary:
    total = len(project.java_assets)
    covered = sum(1 for asset in project.java_assets if not asset.remediation_notes)
    manual = total - covered
    return CoverageSummary(
      category="java",
      total=total,
      covered=covered,
      manual=manual,
      percentage=round((covered / total) * 100, 2) if total else 100.0,
    )

  def _schema_coverage(self, project: MigrationProject) -> CoverageSummary:
    schema_count = len(project.schemas)
    wsdl_count = len(project.services)
    total = schema_count + wsdl_count
    migration = project.metadata.get("schema_migration", {})
    manual = 1 if migration.get("requires_manual_review") else 0
    covered = total - manual if total else 0
    return CoverageSummary(
      category="schema",
      total=total,
      covered=covered,
      manual=manual,
      percentage=round((covered / total) * 100, 2) if total else 100.0,
    )

  def _transport_coverage(self, project: MigrationProject) -> CoverageSummary:
    transport_kinds = {
      NodeKind.MQ_INPUT,
      NodeKind.MQ_OUTPUT,
      NodeKind.MQ_GET,
      NodeKind.HTTP_INPUT,
      NodeKind.HTTP_REQUEST,
      NodeKind.FILE_INPUT,
      NodeKind.FILE_OUTPUT,
    }
    nodes = [n for n in self._all_nodes(project) if n.kind in transport_kinds]
    covered = sum(1 for n in nodes if self._kb.is_automatable(n.kind.value))
    total = len(nodes)
    return CoverageSummary(
      category="transport",
      total=total,
      covered=covered,
      partial=total - covered,
      percentage=round((covered / total) * 100, 2) if total else 100.0,
    )

  def _connector_coverage(self, project: MigrationProject) -> CoverageSummary:
    total = len(project.connectors)
    covered = sum(1 for conn in project.connectors if conn.connector_type)
    return CoverageSummary(
      category="connectors",
      total=total,
      covered=covered,
      percentage=round((covered / total) * 100, 2) if total else 100.0,
    )

  def _api_coverage(self, project: MigrationProject) -> CoverageSummary:
    raml_count = len(project.metadata.get("schema_migration", {}).get("raml_artifacts", {}))
    wsdl_count = len(project.services)
    total = wsdl_count
    covered = min(raml_count, wsdl_count) if wsdl_count else (1 if raml_count else 0)
    return CoverageSummary(
      category="api",
      total=total,
      covered=covered if total else (1 if raml_count else 0),
      partial=max(0, total - covered),
      percentage=round((covered / total) * 100, 2) if total else (100.0 if raml_count else 0.0),
    )

  def _project_coverage(self, project: MigrationProject) -> CoverageSummary:
    node_cov = self._node_coverage(project)
    return CoverageSummary(
      category="project",
      total=node_cov.total,
      covered=node_cov.covered,
      partial=node_cov.partial,
      manual=node_cov.manual,
      unsupported=node_cov.unsupported,
      percentage=node_cov.percentage,
    )

  def _all_nodes(self, project: MigrationProject) -> list[Node]:
    return [node for flow in [*project.flows, *project.subflows] for node in flow.nodes]

  def _node_status(self, node: Node) -> str:
    if self._kb.is_automatable(node.kind.value):
      plan = node.conversion_plan
      if plan and plan.review_items:
        return "manual"
      if plan and plan.confidence < 0.7:
        return "partial"
      if node.compute_graph and node.compute_graph.confidence < 0.7:
        return "partial"
      return "verified"
    automation = self._kb.get_automation_level(node.kind.value)
    if automation in {"PARTIAL", "MANUAL"}:
      return "manual"
    return "unsupported"
