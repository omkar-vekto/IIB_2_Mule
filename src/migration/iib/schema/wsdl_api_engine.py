"""WSDL → Mule APIKit / WSC configuration engine."""
from __future__ import annotations

from pathlib import Path

from migration.iib.knowledge.models.conversion_plan import (
    ConversionPlan,
    PlannedGlobalConfig,
    PlannedNamespace,
    PlannedProcessor,
)
from migration.iib.knowledge.models.base import ArtifactType
from migration.iib.knowledge.schema_registry import SchemaKnowledgeRegistry
from migration.iib.schema.schema_models import WsdlServiceAnalysis


class WsdlApiEngine:
    """Generate APIKit SOAP and Web Service Consumer plans from WSDL analysis."""

    def __init__(self, registry: SchemaKnowledgeRegistry | None = None) -> None:
        self._registry = registry or SchemaKnowledgeRegistry()

    def build_provider_plan(self, analysis: WsdlServiceAnalysis) -> ConversionPlan:
        pattern = self._registry.wsdl_pattern("SOAPInput")
        plan = ConversionPlan.empty(analysis.name, ArtifactType.WSDL, plan_id=f"wsdl:provider:{analysis.name}")
        plan.confidence = analysis.confidence
        plan.metadata["wsdl_analysis"] = analysis.model_dump()
        plan.metadata["service_role"] = "provider"

        config_ref = "apikitSoapConfig"
        port = analysis.ports[0] if analysis.ports else "default"
        wsdl_location = self._wsdl_resource_path(analysis.source_file)

        plan.add_global_configuration(
            PlannedGlobalConfig(
                config_type="apikit-soap:config",
                config_ref=config_ref,
                connector="mule-soapkit-module",
                properties={
                    "wsdlLocation": wsdl_location,
                    "service": analysis.name,
                    "port": port,
                },
                dedupe_key="apikit-soap:config",
            )
        )
        plan.add_processor(
            PlannedProcessor(
                processor_type=pattern.processor if pattern else "apikit-soap:router",
                name=f"{analysis.name} SOAP Router",
                config_ref=config_ref,
                confidence=pattern.confidence if pattern else 0.85,
                reason="WSDL provider maps to APIKit SOAP router",
                evidence=analysis.source_file,
                metadata={
                    "operations": [op.model_dump() for op in analysis.operations],
                    "bindings": analysis.bindings,
                    "ports": analysis.ports,
                    "linked_schemas": analysis.linked_schema_files,
                },
            )
        )
        self._add_fault_metadata(plan, analysis)
        self._add_namespaces(plan)
        return plan

    def build_consumer_plan(self, analysis: WsdlServiceAnalysis) -> ConversionPlan:
        pattern = self._registry.wsdl_pattern("SOAPRequest")
        plan = ConversionPlan.empty(analysis.name, ArtifactType.WSDL, plan_id=f"wsdl:consumer:{analysis.name}")
        plan.confidence = analysis.confidence
        plan.metadata["wsdl_analysis"] = analysis.model_dump()
        plan.metadata["service_role"] = "consumer"

        config_ref = "wscConfig"
        wsdl_location = self._wsdl_resource_path(analysis.source_file)
        plan.add_global_configuration(
            PlannedGlobalConfig(
                config_type="wsc:config",
                config_ref=config_ref,
                connector="mule-wsc-connector",
                properties={
                    "wsdlLocation": wsdl_location,
                    "service": analysis.name,
                    "port": analysis.ports[0] if analysis.ports else "",
                    "address": "",
                },
                dedupe_key="wsc:config",
            )
        )

        for op in analysis.operations:
            plan.add_processor(
                PlannedProcessor(
                    processor_type=pattern.processor if pattern else "wsc:consume",
                    name=op.name,
                    config_ref=config_ref,
                    confidence=pattern.confidence if pattern else 0.85,
                    reason=f"WSDL operation {op.name} maps to wsc:consume",
                    evidence=op.soap_action or op.name,
                    metadata={
                        "operation": op.name,
                        "soap_action": op.soap_action,
                        "input_message": op.input_message,
                        "output_message": op.output_message,
                        "faults": op.faults,
                        "headers": op.headers,
                    },
                )
            )
        self._add_fault_metadata(plan, analysis)
        self._add_namespaces(plan)
        return plan

    def _wsdl_resource_path(self, source_file: str) -> str:
        if not source_file:
            return "api/wsdl/service.wsdl"
        return f"api/wsdl/{Path(source_file).name}"

    def _add_fault_metadata(self, plan: ConversionPlan, analysis: WsdlServiceAnalysis) -> None:
        fault_cfg = self._registry.loader.wsdl_services_raw.get("fault_mapping", {})
        faults = {op.name: op.faults for op in analysis.operations if op.faults}
        if faults:
            plan.metadata["fault_mappings"] = faults
            plan.metadata["fault_strategy"] = fault_cfg.get("default_strategy", "raise-error")

    def _add_namespaces(self, plan: ConversionPlan) -> None:
        prefix, url, loc = self._registry.loader.get_connector_namespace("soapkit")
        if url:
            plan.add_namespace(
                PlannedNamespace(prefix=prefix, namespace_url=url, schema_location=loc)
            )
