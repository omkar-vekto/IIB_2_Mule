"""Artifact-specific reviewers comparing source IR to plans and engine outputs."""
from __future__ import annotations

from migration.iib.ir.iib_ir_models import MigrationProject, Node, NodeKind
from migration.iib.verification.confidence_engine import ConfidenceEngine
from migration.iib.verification.evidence_engine import EvidenceEngine
from migration.iib.verification.verification_models import (
    ArtifactReview,
    ComputeReview,
    ConfidenceBreakdown,
    FlowReview,
    JavaReview,
    NodeReview,
    SchemaReview,
)


class ArtifactReviewers:
  """Deterministic reviewers for flows, nodes, compute, java, schema, and project artifacts."""

  def __init__(self) -> None:
    self._evidence = EvidenceEngine()
    self._confidence = ConfidenceEngine()

  @property
  def evidence_index(self) -> dict:
    return self._evidence.index

  def review_project_artifacts(self, project: MigrationProject) -> list[ArtifactReview]:
    reviews: list[ArtifactReview] = []
    reviews.extend(self._review_esql_modules(project))
    reviews.extend(self._review_java_assets(project))
    reviews.extend(self._review_schemas(project))
    reviews.extend(self._review_services(project))
    reviews.extend(self._review_queues_http_db(project))
    return reviews

  def review_flows(self, project: MigrationProject) -> list[FlowReview]:
    self._evidence.reset()
    flow_reviews: list[FlowReview] = []
    for flow in project.flows:
      node_reviews = [self._review_node(node, flow.name) for node in flow.nodes]
      fr = FlowReview(
        flow_id=flow.name,
        flow_name=flow.name,
        flow_kind="flow",
        node_reviews=node_reviews,
      )
      fr.confidence = self._confidence.flow_confidence(fr)
      fr.coverage.total = len(node_reviews)
      fr.coverage.covered = sum(1 for nr in node_reviews if nr.status == "verified")
      fr.coverage.partial = sum(1 for nr in node_reviews if nr.status == "partial")
      fr.coverage.manual = sum(1 for nr in node_reviews if nr.status == "manual")
      fr.coverage.unsupported = sum(1 for nr in node_reviews if nr.status == "unsupported")
      if fr.coverage.total:
        fr.coverage.percentage = round((fr.coverage.covered / fr.coverage.total) * 100, 2)
      flow_reviews.append(fr)
    for subflow in project.subflows:
      node_reviews = [self._review_node(node, subflow.name) for node in subflow.nodes]
      fr = FlowReview(
        flow_id=subflow.name,
        flow_name=subflow.name,
        flow_kind="subflow",
        node_reviews=node_reviews,
      )
      fr.confidence = self._confidence.flow_confidence(fr)
      flow_reviews.append(fr)
    return flow_reviews

  def all_node_reviews(self, flow_reviews: list[FlowReview]) -> list[NodeReview]:
    return [nr for fr in flow_reviews for nr in fr.node_reviews]

  def _review_node(self, node: Node, flow_name: str) -> NodeReview:
    plan = node.conversion_plan
    evidence = self._evidence.chain_node(node, flow_name, plan)
    conf = self._confidence.node_confidence(node, flow_name)
    status = "verified"
    if conf.manual_review_required:
      status = "manual"
    elif conf.score < 0.7:
      status = "partial"
    elif conf.score < 0.5:
      status = "unsupported"

    validation_issues: list[str] = []
    processor_types: list[str] = []
    if plan:
      validation_issues.extend(f"{t.scope}:{t.rule}" for t in plan.validation_tasks)
      processor_types = [p.processor_type for p in plan.processors]
    if node.compute_graph:
      processor_types.extend(op.processor_type for op in node.compute_graph.operations)

    nr = NodeReview(
      node_id=node.id or node.name,
      node_name=node.name,
      node_kind=node.kind.value,
      flow_name=flow_name,
      status=status,
      confidence=conf,
      evidence=evidence,
      processor_types=sorted(set(processor_types)),
      validation_issues=validation_issues,
    )

    if node.kind == NodeKind.COMPUTE and node.compute_graph:
      nr.compute_review = ComputeReview(
        artifact_id=node.id or node.name,
        artifact_kind="compute",
        name=node.name,
        status=status,
        confidence=conf,
        esql_module=str((node.configuration or {}).get("esqlModule", "")),
        esql_routine=str((node.configuration or {}).get("esqlRoutine", "")),
        operation_count=len(node.compute_graph.operations),
        classifications=list(node.compute_graph.classifications),
        mixed_logic=node.compute_graph.mixed_logic,
        evidence=evidence,
      )

    if node.kind == NodeKind.JAVA_COMPUTE:
      java_meta = (plan.metadata.get("java_migration") if plan else {}) or {}
      nr.java_review = JavaReview(
        artifact_id=node.id or node.name,
        artifact_kind="java",
        name=node.name,
        status=status,
        confidence=conf,
        java_class=str((node.configuration or {}).get("javaClass", "")),
        strategy=str(java_meta.get("overall_strategy", plan.metadata.get("java_strategy", "") if plan else "")),
        api_usages=[u.get("api_name", "") for u in java_meta.get("api_usages", []) if isinstance(u, dict)],
        evidence=evidence,
        validation_issues=list(java_meta.get("validation_issues", [])),
      )

    if node.kind in {NodeKind.SOAP_INPUT, NodeKind.SOAP_REQUEST} and plan:
      nr.schema_review = SchemaReview(
        artifact_id=node.id or node.name,
        artifact_kind="wsdl",
        name=node.name,
        status=status,
        confidence=conf,
        schema_type="wsdl",
        evidence=evidence,
        raml_artifacts=list((plan.metadata.get("generated_raml") or [])),
        metadata={"wsdl_file": plan.metadata.get("wsdl_file", "")},
      )

    return nr

  def _review_esql_modules(self, project: MigrationProject) -> list[ArtifactReview]:
    reviews: list[ArtifactReview] = []
    for transformation in project.transformations:
      for module in transformation.esql_modules:
        reviews.append(
          ArtifactReview(
            artifact_id=module.name,
            artifact_kind="esql",
            name=module.name,
            status="verified" if module.functions else "partial",
            confidence=ConfidenceBreakdown(score=0.9 if module.functions else 0.6, reason="ESQL module parsed"),
            metadata={"functions": module.functions, "source_file": module.source_file},
          )
        )
    return reviews

  def _review_java_assets(self, project: MigrationProject) -> list[ArtifactReview]:
    reviews: list[ArtifactReview] = []
    for asset in project.java_assets:
      manual = bool(asset.remediation_notes or asset.uses_mb_api)
      reviews.append(
        ArtifactReview(
          artifact_id=asset.source_file,
          artifact_kind="java",
          name=asset.classes[0] if asset.classes else asset.source_file,
          status="manual" if manual else "verified",
          confidence=ConfidenceBreakdown(
            score=0.6 if manual else 0.9,
            reason="IBM MB API usage requires review" if asset.uses_mb_api else "Standard Java asset",
            manual_review_required=manual,
          ),
          validation_issues=list(asset.remediation_notes),
          metadata={"package": asset.package, "imports": asset.imports[:10]},
        )
      )
    return reviews

  def _review_schemas(self, project: MigrationProject) -> list[ArtifactReview]:
    migration = project.metadata.get("schema_migration", {})
    analyses = {a["name"]: a for a in migration.get("schema_analyses", [])}
    reviews: list[ArtifactReview] = []
    seen: set[str] = set()
    for schema in project.schemas:
      if schema.name in seen:
        continue
      seen.add(schema.name)
      analysis = analyses.get(schema.name.split(".")[0], {})
      reviews.append(
        SchemaReview(
          artifact_id=schema.name,
          artifact_kind="xsd",
          name=schema.name,
          schema_type="xsd",
          status="partial" if analysis.get("requires_manual_review") else "verified",
          target_namespace=str(analysis.get("target_namespace") or schema.restrictions.get("targetNamespace", "")),
          confidence=ConfidenceBreakdown(
            score=float(analysis.get("confidence", 0.85)),
            reason="XSD schema analysis",
            manual_review_required=bool(analysis.get("requires_manual_review")),
          ),
          validation_issues=list(analysis.get("validation_issues", [])),
          raml_artifacts=[k for k in migration.get("raml_artifacts", {}) if schema.name in k],
        )
      )
    return reviews

  def _review_services(self, project: MigrationProject) -> list[ArtifactReview]:
    migration = project.metadata.get("schema_migration", {})
    analyses = {a["name"]: a for a in migration.get("wsdl_analyses", [])}
    reviews: list[ArtifactReview] = []
    for service in project.services:
      analysis = analyses.get(service.name, {})
      reviews.append(
        SchemaReview(
          artifact_id=service.name,
          artifact_kind="wsdl",
          name=service.name,
          schema_type="wsdl",
          status="partial" if analysis.get("requires_manual_review") else "verified",
          target_namespace=str(service.namespace or ""),
          confidence=ConfidenceBreakdown(
            score=float(analysis.get("confidence", 0.85)),
            reason="WSDL service analysis",
          ),
          validation_issues=list(analysis.get("validation_issues", [])),
          metadata={"operations": [op.name for op in service.operations]},
        )
      )
    return reviews

  def _review_queues_http_db(self, project: MigrationProject) -> list[ArtifactReview]:
    reviews: list[ArtifactReview] = []
    graph = project.project_graph
    if not graph:
      return reviews
    for artifact in graph.artifacts:
      if artifact.kind in {"queue", "http_endpoint", "database", "wsdl", "xsd"}:
        reviews.append(
          ArtifactReview(
            artifact_id=artifact.artifact_id,
            artifact_kind=artifact.kind,
            name=artifact.name,
            status="verified" if artifact.supported else "manual",
            confidence=ConfidenceBreakdown(
              score=0.9 if artifact.supported else 0.5,
              reason=f"Project intelligence artifact {artifact.kind}",
            ),
            metadata=artifact.metadata,
          )
        )
    return reviews
