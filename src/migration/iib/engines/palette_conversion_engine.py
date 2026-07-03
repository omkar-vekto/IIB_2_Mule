"""Palette Conversion Engine — Node IR + knowledge → ConversionPlan (no XML)."""
from __future__ import annotations

from typing import Any

from migration.iib.engines.migration_context import MigrationContext
from migration.iib.intelligence.plan_context_enricher import enrich_conversion_plans_with_project_context
from migration.iib.generators.mule_names import MuleNames
from migration.iib.ir.iib_ir_models import Node, NodeKind
from migration.iib.knowledge.models.base import ArtifactType, AutomationLevel
from migration.iib.knowledge.models.conversion_plan import (
    ConversionPlan,
    ManualAction,
    PlannedDependency,
    PlannedGlobalConfig,
    PlannedNamespace,
    PlannedProcessor,
    ValidationTask,
)
from migration.iib.knowledge.models.palette import PaletteKnowledgeEntry
from migration.iib.knowledge.registry import KnowledgeRegistry

CONNECTOR_POM_KEY: dict[str, str] = {
    "mule-ibm-mq-connector": "ibm_mq",
    "mule-http-connector": "http",
    "mule-db-connector": "database",
    "mule-file-connector": "file",
    "mule-java-module": "java_module",
    "mule-vm-connector": "vm",
    "mule-wsc-connector": "wsc",
    "mule-soapkit-module": "soapkit",
    "mule-kafka-connector": "kafka",
    "mule-mqtt-connector": "mqtt",
}

NAMESPACE_CONNECTOR_KEY: dict[str, str] = {
    "ibm-mq": "ibm_mq",
    "http": "http_listener",
    "db": "database",
    "file": "file",
    "ee": "ee",
    "java": "java",
    "vm": "vm",
    "wsc": "wsc",
    "apikit-soap": "soapkit",
}


class PaletteConversionEngine:
    """Translate IBM palette Node IR into a deterministic ConversionPlan."""

    SUPPORTED_KINDS: frozenset[NodeKind] = frozenset(
        {
            NodeKind.MQ_INPUT,
            NodeKind.MQ_OUTPUT,
            NodeKind.COMPUTE,
            NodeKind.THROW,
            NodeKind.TRACE,
            NodeKind.FILTER,
            NodeKind.HTTP_INPUT,
            NodeKind.HTTP_REQUEST,
            NodeKind.DATABASE,
            NodeKind.FILE_INPUT,
            NodeKind.FILE_OUTPUT,
            NodeKind.JAVA_COMPUTE,
        }
    )

    def __init__(self, registry: KnowledgeRegistry | None = None) -> None:
        self._registry = registry or KnowledgeRegistry()

    def supports(self, node: Node) -> bool:
        return node.kind in self.SUPPORTED_KINDS

    def convert(self, node: Node, context: MigrationContext) -> ConversionPlan | None:
        if not self.supports(node):
            return None
        knowledge = context.registry.get_palette(node.kind.value) if context.registry else self._registry.get_palette(node.kind.value)
        if knowledge is None:
            return None
        return self._pipeline(node, knowledge, context)

    def convert_project(self, context: MigrationContext) -> dict[str, ConversionPlan]:
        plans: dict[str, ConversionPlan] = {}
        for flow in [*context.project.flows, *context.project.subflows]:
            for node in flow.nodes:
                plan = self.convert(node, context)
                if plan:
                    node.conversion_plan = plan
                    plans[node.id or node.name] = plan
        enrich_conversion_plans_with_project_context(context.project)
        from migration.iib.schema.schema_plan_enricher import enrich_conversion_plans_with_schema_context

        enrich_conversion_plans_with_schema_context(context.project)
        return plans

    def _pipeline(self, node: Node, knowledge: PaletteKnowledgeEntry, context: MigrationContext) -> ConversionPlan:
        plan = ConversionPlan.empty(
            artifact_id=node.kind.value,
            artifact_type=ArtifactType.PALETTE,
            plan_id=f"palette:{node.id or node.name}:{node.kind.value}",
        )
        plan.metadata["node_id"] = node.id
        plan.metadata["node_name"] = node.name
        plan.metadata["iib_class"] = knowledge.iib_class

        cfg = self._merged_configuration(node)
        self._validate_required_properties(plan, node, knowledge, cfg)
        self._resolve_runtime_behaviour(plan, node, knowledge, cfg, context)
        self._plan_processors(plan, node, knowledge, cfg, context)
        self._plan_global_configurations(plan, knowledge, context)
        self._plan_namespaces(plan, knowledge, context)
        self._plan_dependencies(plan, knowledge, context)
        self._plan_validation_tasks(plan, node, knowledge, cfg, context)
        self._plan_review_items(plan, node, knowledge)
        self._plan_manual_actions(plan, node, knowledge)
        self._plan_confidence(plan, knowledge)
        if node.kind == NodeKind.JAVA_COMPUTE:
            from migration.iib.java.java_plan_enricher import enrich_java_conversion_plan

            enrich_java_conversion_plan(plan, node, context)
        if node.kind in {NodeKind.SOAP_INPUT, NodeKind.SOAP_REQUEST}:
            from migration.iib.schema.schema_plan_enricher import enrich_schema_conversion_plan

            enrich_schema_conversion_plan(plan, node, context)
        return plan

    def _merged_configuration(self, node: Node) -> dict[str, Any]:
        merged = dict(node.properties or {})
        merged.update(node.configuration or {})
        return merged

    def _validate_required_properties(
        self,
        plan: ConversionPlan,
        node: Node,
        knowledge: PaletteKnowledgeEntry,
        cfg: dict[str, Any],
    ) -> None:
        for prop_name in knowledge.required_properties:
            if prop_name not in cfg or cfg[prop_name] in (None, ""):
                plan.add_validation_task(
                    ValidationTask(
                        task_id=f"{node.id or node.name}:missing:{prop_name}",
                        scope="property",
                        rule="required_property",
                        severity="error",
                        message=f"Required property '{prop_name}' is missing for {node.kind.value}",
                        artifact_ref=node.id or node.name,
                    )
                )
                plan.add_warning(
                    "MISSING_REQUIRED_PROPERTY",
                    f"Missing required property: {prop_name}",
                    severity="error",
                    artifact_ref=node.id or node.name,
                )

    def _resolve_runtime_behaviour(
        self,
        plan: ConversionPlan,
        node: Node,
        knowledge: PaletteKnowledgeEntry,
        cfg: dict[str, Any],
        context: MigrationContext,
    ) -> None:
        if not knowledge.transaction_behaviour.supported:
            return
        txn_mode = str(cfg.get("transactionMode", "")).strip()
        if not txn_mode:
            return
        mule_action = context.registry.loader.get_transaction_action(txn_mode) if context.registry else "NONE"
        if mule_action == "NONE" and txn_mode.lower() not in {"", "none"}:
            plan.add_validation_task(
                ValidationTask(
                    task_id=f"{node.id or node.name}:txn:{txn_mode}",
                    scope="runtime",
                    rule="transaction_mode",
                    severity="warning",
                    message=f"Transaction mode '{txn_mode}' mapped to Mule action '{mule_action}'",
                    artifact_ref=node.id or node.name,
                )
            )
        plan.metadata["transaction_mode"] = txn_mode
        plan.metadata["mule_transaction_action"] = mule_action

    def _plan_processors(
        self,
        plan: ConversionPlan,
        node: Node,
        knowledge: PaletteKnowledgeEntry,
        cfg: dict[str, Any],
        context: MigrationContext,
    ) -> None:
        if node.kind == NodeKind.COMPUTE:
            self._plan_compute_processors(plan, node, knowledge, context)
            return

        processor_type = self._primary_processor_type(node, knowledge, cfg)
        config_ref = self._config_ref_for_kind(node.kind, context.names)
        processor = PlannedProcessor(
            processor_type=processor_type,
            name=node.name or node.kind.value,
            config_ref=config_ref,
            classifications=[knowledge.categories[0]] if knowledge.categories else [],
            confidence=knowledge.confidence,
            reason=f"{node.kind.value} maps to {processor_type} per palette knowledge",
            evidence=knowledge.mule_equivalent,
            metadata=self._processor_metadata(node, cfg),
        )
        plan.add_processor(processor)

    def _plan_compute_processors(
        self,
        plan: ConversionPlan,
        node: Node,
        knowledge: PaletteKnowledgeEntry,
        context: MigrationContext,
    ) -> None:
        graph = node.compute_graph
        operations = graph.operations if graph and graph.operations else node.compute_operations
        if not operations:
            plan.add_processor(
                PlannedProcessor(
                    processor_type="ee:transform",
                    name=node.name or "Compute",
                    confidence=0.5,
                    reason="No compute operation graph resolved — fallback transform planned",
                    evidence="compute_graph empty",
                    metadata={"fallback": True},
                )
            )
            plan.add_warning(
                "COMPUTE_GRAPH_MISSING",
                "Compute node has no operation graph; planned single transform fallback",
                artifact_ref=node.id or node.name,
            )
            return

        for operation in sorted(operations, key=lambda item: item.order):
            plan.add_processor(
                PlannedProcessor(
                    processor_type=operation.processor_type,
                    name=f"{node.name or 'Compute'}:{operation.operation_id}",
                    config_ref=self._config_ref_for_processor(operation.processor_type, context.names),
                    source_operation_ids=[operation.operation_id],
                    classifications=list(operation.classifications),
                    confidence=operation.confidence,
                    reason=operation.reason,
                    evidence=operation.evidence,
                    metadata={
                        "statement_kind": operation.statement_kind,
                        "source_index": operation.source_index,
                        "dependencies": operation.dependencies,
                        **(operation.metadata or {}),
                    },
                )
            )
        if graph and graph.mixed_logic:
            plan.add_review_item(
                item_id=f"{node.id or node.name}:mixed_logic",
                title="Mixed logic Compute node",
                reason="Compute routine contains multiple classification dimensions",
                confidence=graph.confidence,
                artifact_ref=node.id or node.name,
                evidence=",".join(graph.classifications),
            )
        from migration.iib.semantic.message_tree_plan_enricher import enrich_conversion_plan_message_trees

        enrich_conversion_plan_message_trees(
            plan,
            operations,
            artifact_ref=node.id or node.name,
        )

    def _primary_processor_type(self, node: Node, knowledge: PaletteKnowledgeEntry, cfg: dict[str, Any]) -> str:
        if node.kind == NodeKind.DATABASE:
            return self._database_processor_type(cfg)
        equivalent = knowledge.mule_equivalent or "logger"
        if ":" in equivalent:
            return equivalent
        mapping = {
            "choice": "choice",
            "logger": "logger",
            "raise-error": "raise-error",
            "flow-ref": "flow-ref",
            "set-payload": "set-payload",
            "set-variable": "set-variable",
            "scheduler": "scheduler",
        }
        return mapping.get(equivalent, equivalent)

    def _database_processor_type(self, cfg: dict[str, Any]) -> str:
        sql = str(cfg.get("sql", "SELECT 1")).strip().upper()
        if sql.startswith("INSERT"):
            return "db:insert"
        if sql.startswith("UPDATE") or sql.startswith("DELETE"):
            return "db:update"
        if sql.startswith("CALL"):
            return "db:stored-procedure"
        return "db:select"

    def _processor_metadata(self, node: Node, cfg: dict[str, Any]) -> dict[str, Any]:
        meta = dict(cfg)
        if node.kind == NodeKind.MQ_INPUT:
            meta.setdefault("destination", cfg.get("queueName", "${ibmmq.queue.input}"))
            meta.setdefault("transactionalAction", cfg.get("transactionMode", "ALWAYS_BEGIN"))
        if node.kind == NodeKind.MQ_OUTPUT:
            meta.setdefault("destination", cfg.get("queueName", "${ibmmq.queue.output}"))
        if node.kind == NodeKind.HTTP_INPUT:
            meta.setdefault("path", cfg.get("path", cfg.get("httpPath", "/*")))
            meta.setdefault("allowedMethods", cfg.get("httpMethodRestriction", "GET,POST,PUT,DELETE"))
        if node.kind == NodeKind.HTTP_REQUEST:
            meta.setdefault("method", cfg.get("httpMethod", "POST"))
            meta.setdefault("path", cfg.get("path", "/"))
            meta.setdefault("responseTimeout", cfg.get("timeout", "30000"))
        if node.kind == NodeKind.FILTER:
            meta.setdefault("filterExpression", cfg.get("filterExpression", "payload != null"))
        if node.kind == NodeKind.THROW:
            meta.setdefault("errorType", cfg.get("exceptionName", "APP:ERROR"))
            meta.setdefault("description", cfg.get("message", "Error from IIB Throw node"))
        if node.kind == NodeKind.TRACE:
            meta.setdefault("level", cfg.get("traceLevel", "INFO"))
            meta.setdefault("message", cfg.get("message", "IIB Trace node"))
        if node.kind == NodeKind.FILE_INPUT:
            meta.setdefault("directory", cfg.get("inputDirectory", "${file.workingDir}"))
        if node.kind == NodeKind.FILE_OUTPUT:
            meta.setdefault("path", cfg.get("outputDirectory", "${file.outputDir}"))
        if node.kind == NodeKind.JAVA_COMPUTE:
            meta.setdefault("javaClass", cfg.get("javaClass", "com.example.MigrationTransform"))
        return meta

    def _plan_global_configurations(
        self,
        plan: ConversionPlan,
        knowledge: PaletteKnowledgeEntry,
        context: MigrationContext,
    ) -> None:
        names = context.names
        for config_name in knowledge.required_global_configurations:
            planned = self._global_config_for_ref(config_name, names)
            if planned:
                plan.add_global_configuration(planned)

        for processor in plan.processors:
            prefix = processor.processor_type.split(":", 1)[0]
            planned = self._global_config_for_prefix(prefix, names)
            if planned:
                plan.add_global_configuration(planned)

    def _global_config_for_ref(self, config_ref: str, names: MuleNames) -> PlannedGlobalConfig | None:
        specs: list[tuple[str, str, str, str]] = [
            (names.ibm_mq_config, "ibm-mq:config", "ibm-mq", "mule-ibm-mq-connector"),
            (names.http_listener_config, "http:listener-config", "http", "mule-http-connector"),
            (names.http_request_config, "http:request-config", "http", "mule-http-connector"),
            (names.db_config, "db:config", "db", "mule-db-connector"),
            (names.file_config, "file:config", "file", "mule-file-connector"),
            (names.vm_config, "vm:config", "vm", "mule-vm-connector"),
            (names.wsc_config, "wsc:config", "wsc", "mule-wsc-connector"),
            (names.soapkit_config, "apikit-soap:config", "apikit-soap", "mule-soapkit-module"),
        ]
        for ref, config_type, dedupe_key, connector in specs:
            if config_ref == ref:
                return PlannedGlobalConfig(
                    config_type=config_type,
                    config_ref=ref,
                    connector=connector,
                    dedupe_key=dedupe_key,
                    properties={"planned": True},
                )
        return PlannedGlobalConfig(
            config_type="config",
            config_ref=config_ref,
            dedupe_key=config_ref,
            properties={"planned": True},
        )

    def _global_config_for_prefix(self, prefix: str, names: MuleNames) -> PlannedGlobalConfig | None:
        prefix_map = {
            "ibm-mq": (names.ibm_mq_config, "ibm-mq:config", "ibm-mq", "mule-ibm-mq-connector"),
            "http": (names.http_listener_config, "http:listener-config", "http", "mule-http-connector"),
            "db": (names.db_config, "db:config", "db", "mule-db-connector"),
            "file": (names.file_config, "file:config", "file", "mule-file-connector"),
            "java": (None, "java:config", "java", "mule-java-module"),
            "vm": (names.vm_config, "vm:config", "vm", "mule-vm-connector"),
            "wsc": (names.wsc_config, "wsc:config", "wsc", "mule-wsc-connector"),
        }
        item = prefix_map.get(prefix)
        if not item:
            return None
        config_ref, config_type, dedupe_key, connector = item
        return PlannedGlobalConfig(
            config_type=config_type,
            config_ref=config_ref or dedupe_key,
            connector=connector,
            dedupe_key=dedupe_key,
            properties={"planned": True},
        )

    def _plan_namespaces(
        self,
        plan: ConversionPlan,
        knowledge: PaletteKnowledgeEntry,
        context: MigrationContext,
    ) -> None:
        loader = context.registry.loader if context.registry else self._registry.loader
        seen: set[str] = set()
        for processor in plan.processors:
            prefix = processor.processor_type.split(":", 1)[0]
            if prefix in seen:
                continue
            seen.add(prefix)
            if prefix == "ee":
                plan.add_namespace(
                    PlannedNamespace(
                        prefix="ee",
                        namespace_url="http://www.mulesoft.org/schema/mule/ee/core",
                        schema_location="http://www.mulesoft.org/schema/mule/ee/core/current/mule-ee.xsd",
                    )
                )
                continue
            connector_key = NAMESPACE_CONNECTOR_KEY.get(prefix, prefix.replace("-", "_"))
            ns_prefix, ns_url, schema_loc = loader.get_connector_namespace(connector_key)
            if ns_url:
                plan.add_namespace(
                    PlannedNamespace(prefix=ns_prefix or prefix, namespace_url=ns_url, schema_location=schema_loc)
                )

    def _plan_dependencies(
        self,
        plan: ConversionPlan,
        knowledge: PaletteKnowledgeEntry,
        context: MigrationContext,
    ) -> None:
        loader = context.registry.loader if context.registry else self._registry.loader
        connector_ids = set(knowledge.required_dependencies)
        for config in plan.global_configurations:
            if config.connector:
                connector_ids.add(config.connector)
        for artifact_id in connector_ids:
            pom_key = CONNECTOR_POM_KEY.get(artifact_id, artifact_id.replace("mule-", "").replace("-connector", "").replace("-module", "_module"))
            pom = loader.get_connector_pom(pom_key)
            if not pom:
                plan.add_warning(
                    "MISSING_DEPENDENCY_MAPPING",
                    f"No POM mapping found for connector '{artifact_id}'",
                    artifact_ref=plan.source_artifact_id,
                )
                continue
            plan.add_dependency(
                PlannedDependency(
                    group_id=pom.get("groupId", ""),
                    artifact_id=pom.get("artifactId", artifact_id),
                    version=pom.get("version", ""),
                    classifier=pom.get("classifier", "mule-plugin") or "mule-plugin",
                    dedupe_key=pom.get("artifactId", artifact_id),
                    reason=f"Required by palette node {knowledge.artifact_id}",
                )
            )

    def _plan_validation_tasks(
        self,
        plan: ConversionPlan,
        node: Node,
        knowledge: PaletteKnowledgeEntry,
        cfg: dict[str, Any],
        context: MigrationContext,
    ) -> None:
        if knowledge.automation_level == AutomationLevel.NONE or not knowledge.automatable:
            plan.add_validation_task(
                ValidationTask(
                    task_id=f"{node.id or node.name}:unsupported",
                    scope="feature",
                    rule="unsupported_automation",
                    severity="error",
                    message=f"{node.kind.value} is not fully automatable",
                    artifact_ref=node.id or node.name,
                )
            )

        for connector in knowledge.required_connectors:
            pom_key = CONNECTOR_POM_KEY.get(connector, "")
            if pom_key and not context.registry.loader.get_connector_pom(pom_key):
                plan.add_validation_task(
                    ValidationTask(
                        task_id=f"{node.id or node.name}:connector:{connector}",
                        scope="connector",
                        rule="connector_availability",
                        severity="warning",
                        message=f"Connector '{connector}' has no registered POM coordinates",
                        artifact_ref=node.id or node.name,
                    )
                )

        for config_name in knowledge.required_global_configurations:
            if not config_name:
                plan.add_validation_task(
                    ValidationTask(
                        task_id=f"{node.id or node.name}:config:missing",
                        scope="configuration",
                        rule="missing_global_config",
                        severity="warning",
                        message="Palette knowledge references an empty global configuration name",
                        artifact_ref=node.id or node.name,
                    )
                )

        if node.kind == NodeKind.JAVA_COMPUTE and not cfg.get("javaClass"):
            plan.add_validation_task(
                ValidationTask(
                    task_id=f"{node.id or node.name}:java:class",
                    scope="property",
                    rule="missing_java_class",
                    severity="error",
                    message="JavaCompute node is missing javaClass property",
                    artifact_ref=node.id or node.name,
                )
            )

    def _plan_review_items(self, plan: ConversionPlan, node: Node, knowledge: PaletteKnowledgeEntry) -> None:
        for rule in knowledge.manual_review_rules:
            plan.add_review_item(
                item_id=f"{node.id or node.name}:review:{rule.condition}",
                title=f"Review {node.kind.value}",
                reason=rule.reason,
                confidence=plan.confidence or knowledge.confidence,
                artifact_ref=node.id or node.name,
                evidence=rule.condition,
            )
        if knowledge.automation_level == AutomationLevel.PARTIAL:
            plan.add_review_item(
                item_id=f"{node.id or node.name}:partial",
                title=f"Partial automation for {node.kind.value}",
                reason="Knowledge base marks this palette node as PARTIAL automation",
                confidence=knowledge.confidence,
                artifact_ref=node.id or node.name,
            )

    def _plan_manual_actions(self, plan: ConversionPlan, node: Node, knowledge: PaletteKnowledgeEntry) -> None:
        if node.kind == NodeKind.JAVA_COMPUTE:
            java_class = (node.configuration or {}).get("javaClass", "")
            plan.add_manual_action(
                ManualAction(
                    action_id=f"{node.id or node.name}:java_refactor",
                    title="Refactor JavaCompute to Mule Java module",
                    description=f"Migrate {java_class or 'Java class'} from MbMessage API to MuleEventContext",
                    priority="high",
                    artifact_ref=node.id or node.name,
                )
            )
        if knowledge.fallback_behaviour.strategy == "manual_review":
            plan.add_manual_action(
                ManualAction(
                    action_id=f"{node.id or node.name}:manual",
                    title=f"Manual migration for {node.kind.value}",
                    description=knowledge.fallback_behaviour.message or "Manual remediation required",
                    priority="high",
                    artifact_ref=node.id or node.name,
                )
            )

    def _plan_confidence(self, plan: ConversionPlan, knowledge: PaletteKnowledgeEntry) -> None:
        if plan.processors:
            plan.confidence = min(processor.confidence for processor in plan.processors)
        else:
            plan.confidence = knowledge.confidence
        if plan.validation_tasks:
            error_count = sum(1 for task in plan.validation_tasks if task.severity == "error")
            if error_count:
                plan.confidence = min(plan.confidence, 0.5)

    def _config_ref_for_kind(self, kind: NodeKind, names: MuleNames) -> str | None:
        mapping = {
            NodeKind.MQ_INPUT: names.ibm_mq_config,
            NodeKind.MQ_OUTPUT: names.ibm_mq_config,
            NodeKind.HTTP_INPUT: names.http_listener_config,
            NodeKind.HTTP_REQUEST: names.http_request_config,
            NodeKind.DATABASE: names.db_config,
            NodeKind.FILE_INPUT: names.file_config,
            NodeKind.FILE_OUTPUT: names.file_config,
        }
        return mapping.get(kind)

    def _config_ref_for_processor(self, processor_type: str, names: MuleNames) -> str | None:
        prefix = processor_type.split(":", 1)[0]
        mapping = {
            "ibm-mq": names.ibm_mq_config,
            "http": names.http_request_config,
            "db": names.db_config,
            "file": names.file_config,
            "java": None,
        }
        return mapping.get(prefix)
