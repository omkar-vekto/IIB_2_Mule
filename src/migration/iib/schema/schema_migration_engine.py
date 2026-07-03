"""Enterprise Schema & API Migration Engine orchestrator."""
from __future__ import annotations

from migration.iib.ir.iib_ir_models import MigrationProject, NodeKind
from migration.iib.knowledge.models.base import ArtifactType
from migration.iib.knowledge.models.conversion_plan import ConversionPlan, PlannedProcessor, ValidationTask
from migration.iib.knowledge.schema_registry import SchemaKnowledgeRegistry
from migration.iib.schema.dfdl_mrm_classifier import DfdlMrmClassifier
from migration.iib.schema.raml_engine import RamlGenerationEngine
from migration.iib.schema.schema_analyzer import SchemaAnalyzer
from migration.iib.schema.schema_models import SchemaMigrationResult
from migration.iib.schema.schema_validator import SchemaValidator
from migration.iib.schema.wsdl_api_engine import WsdlApiEngine


class SchemaMigrationEngine:
    """Analyze schemas and generate RAML / API migration artifacts."""

    def __init__(self, registry: SchemaKnowledgeRegistry | None = None) -> None:
        self._registry = registry or SchemaKnowledgeRegistry()
        self._analyzer = SchemaAnalyzer(self._registry)
        self._validator = SchemaValidator(self._registry)
        self._raml = RamlGenerationEngine(self._registry)
        self._wsdl = WsdlApiEngine(self._registry)
        self._dfdl_mrm = DfdlMrmClassifier(self._registry)

    def migrate(self, project: MigrationProject) -> SchemaMigrationResult:
        schema_analyses, wsdl_analyses = self._analyzer.analyze_project(project)
        dfdl_mrm = self._dfdl_mrm.classify_project(project)
        raml_artifacts = self._raml.generate(schema_analyses, project_name=project.name)

        schema_plans: dict[str, dict] = {}
        for doc in schema_analyses:
            plan = self._schema_plan(doc, raml_artifacts)
            schema_plans[doc.name] = plan.model_dump()

        wsdl_plans: dict[str, dict] = {}
        for wsdl in wsdl_analyses:
            role = self._wsdl_role(project, wsdl.name)
            plan = (
                self._wsdl.build_provider_plan(wsdl)
                if role == "provider"
                else self._wsdl.build_consumer_plan(wsdl)
            )
            wsdl_plans[wsdl.name] = plan.model_dump()

        result = SchemaMigrationResult(
            schema_analyses=schema_analyses,
            wsdl_analyses=wsdl_analyses,
            dfdl_mrm=dfdl_mrm,
            raml_artifacts=raml_artifacts,
            schema_plans=schema_plans,
            wsdl_plans=wsdl_plans,
            confidence=self._overall_confidence(schema_analyses, wsdl_analyses, dfdl_mrm),
            requires_manual_review=any(
                item.requires_manual_review
                for item in [*schema_analyses, *wsdl_analyses, *dfdl_mrm]
            ),
        )
        return self._validator.validate_migration(result)

    def _schema_plan(self, doc, raml_artifacts: dict[str, str]) -> ConversionPlan:
        plan = ConversionPlan.empty(doc.name, ArtifactType.XSD, plan_id=f"xsd:{doc.name}")
        plan.confidence = doc.confidence
        plan.metadata["schema_analysis"] = doc.model_dump()
        plan.metadata["raml_artifacts"] = {
            key: value for key, value in raml_artifacts.items() if f"/{doc.name}." in key or doc.name in key
        }
        plan.metadata["target_namespace"] = doc.target_namespace
        plan.metadata["shared_schema"] = doc.shared
        plan.add_processor(
            PlannedProcessor(
                processor_type="raml:datatype",
                name=f"{doc.name} RAML Library",
                confidence=doc.confidence,
                reason="XSD document maps to reusable RAML type library",
                evidence=doc.source_file,
                dwl_files={
                    key.split("/")[-1]: value
                    for key, value in raml_artifacts.items()
                    if doc.name in key and key.endswith(".raml")
                },
                metadata={"types": [t.name for t in doc.types], "imports": doc.imports},
            )
        )
        for issue in doc.validation_issues:
            code, _, detail = (issue + "::").split(":", 2)
            plan.add_validation_task(
                ValidationTask(
                    task_id=f"xsd:{doc.name}:{issue}",
                    scope="schema",
                    rule=code,
                    severity="error" if code == "broken_import" else "warning",
                    message=detail or issue,
                    artifact_ref=doc.name,
                )
            )
        if doc.requires_manual_review:
            plan.add_review_item(
                item_id=f"{doc.name}:schema_review",
                title=f"Review XSD migration for {doc.name}",
                reason="Unresolved imports or circular references detected",
                confidence=doc.confidence,
                artifact_ref=doc.name,
            )
        return plan

    def _wsdl_role(self, project: MigrationProject, service_name: str) -> str:
        for flow in [*project.flows, *project.subflows]:
            for node in flow.nodes:
                if node.kind == NodeKind.SOAP_INPUT:
                    cfg = node.configuration or {}
                    wsdl_file = str(cfg.get("wsdlFile", ""))
                    if service_name.lower() in wsdl_file.lower() or not wsdl_file:
                        return "provider"
                if node.kind == NodeKind.SOAP_REQUEST:
                    return "consumer"
        return "provider"

    def _overall_confidence(self, schemas, wsdls, dfdl_mrm) -> float:
        scores = [item.confidence for item in [*schemas, *wsdls, *dfdl_mrm]]
        if not scores:
            return 1.0
        return round(sum(scores) / len(scores), 3)


def build_schema_migration(project: MigrationProject) -> SchemaMigrationResult:
    """Entry point used by IR builder and palette engine."""
    engine = SchemaMigrationEngine()
    result = engine.migrate(project)
    project.metadata["schema_migration"] = result.model_dump()
    return result
