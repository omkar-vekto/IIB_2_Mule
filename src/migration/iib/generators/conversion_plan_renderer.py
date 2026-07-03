"""Render ConversionPlan objects into Mule XML fragments."""
from __future__ import annotations

from dataclasses import dataclass, field

from migration.iib.generators.compute_processor_generator import ComputeProcessorGenerator
from migration.iib.generators.mule_names import MuleNames
from migration.iib.generators.processor_renderers import PROCESSOR_RENDERERS, render_planned_processor
from migration.iib.ir.iib_ir_models import ComputeSemanticOperation
from migration.iib.knowledge.models.conversion_plan import (
    ConversionPlan,
    PlannedGlobalConfig,
    PlannedNamespace,
    PlannedProcessor,
)


@dataclass
class PlanRenderResult:
    xml_lines: list[str] = field(default_factory=list)
    dwl_files: dict[str, str] = field(default_factory=dict)
    namespaces: dict[str, str] = field(default_factory=dict)
    validation_issues: list[str] = field(default_factory=list)
    rendered_processors: list[str] = field(default_factory=list)


class ConversionPlanRenderer:
    """Convert a ConversionPlan into Mule XML without IBM node knowledge."""

    def __init__(self, compute_renderer: ComputeProcessorGenerator | None = None) -> None:
        self._compute_renderer = compute_renderer or ComputeProcessorGenerator()

    def render(
        self,
        plan: ConversionPlan,
        *,
        names: MuleNames,
        doc_name: str,
        safe_name: str,
    ) -> PlanRenderResult:
        result = PlanRenderResult()
        mapping_index = 0

        for processor in plan.processors:
            enriched = self._enrich_processor(processor, plan)
            lines, dwl = self._render_processor(
                enriched,
                names=names,
                doc_name=doc_name,
                safe_name=safe_name,
                mapping_index=mapping_index,
            )
            result.xml_lines.extend(lines)
            result.dwl_files.update(dwl)
            result.rendered_processors.append(processor.processor_type)
            if processor.processor_type == "ee:transform" and dwl:
                mapping_index += 1

        for namespace in plan.namespaces:
            if namespace.prefix and namespace.namespace_url:
                result.namespaces[f"xmlns:{namespace.prefix}"] = namespace.namespace_url

        result.validation_issues.extend(self._validate_render(plan, result))
        return result

    def collect_namespaces(self, plans: list[ConversionPlan]) -> dict[str, str]:
        namespaces: dict[str, str] = {}
        for plan in plans:
            for namespace in plan.namespaces:
                if namespace.prefix and namespace.namespace_url:
                    namespaces[f"xmlns:{namespace.prefix}"] = namespace.namespace_url
        return namespaces

    def render_global_configurations(self, plans: list[ConversionPlan]) -> list[str]:
        """Render deduplicated global configuration planning stubs from plans."""
        lines: list[str] = []
        seen: set[str] = set()
        for plan in plans:
            for config in plan.global_configurations:
                key = config.dedupe_key or config.config_ref
                if key in seen:
                    continue
                seen.add(key)
                lines.extend(self._render_global_config_stub(config))
        return lines

    def _render_processor(
        self,
        processor: PlannedProcessor,
        *,
        names: MuleNames,
        doc_name: str,
        safe_name: str,
        mapping_index: int,
    ) -> tuple[list[str], dict[str, str]]:
        if processor.source_operation_ids:
            operation = self._planned_to_operation(processor)
            return self._compute_renderer.render_from_planned_operation(
                operation,
                names=names,
                safe_name=safe_name,
                doc_name=doc_name,
                mapping_index=mapping_index,
            )
        if processor.processor_type in PROCESSOR_RENDERERS:
            return render_planned_processor(processor, doc_name, names), {}
        return [f'<!-- unsupported planned processor: {processor.processor_type} -->'], {}

    def _planned_to_operation(self, processor: PlannedProcessor) -> ComputeSemanticOperation:
        return ComputeSemanticOperation(
            operation_id=processor.source_operation_ids[0] if processor.source_operation_ids else processor.name,
            order=0,
            processor_type=processor.processor_type,
            source_text=processor.evidence,
            expression=processor.metadata.get("expression") if processor.metadata else None,
            classifications=list(processor.classifications),
            confidence=processor.confidence,
            reason=processor.reason,
            evidence=processor.evidence,
            metadata=dict(processor.metadata or {}),
        )

    def _render_global_config_stub(self, config: PlannedGlobalConfig) -> list[str]:
        return [
            f'<!-- planned global config: {config.config_type} ref="{config.config_ref}" '
            f'dedupe="{config.dedupe_key}" connector="{config.connector}" -->',
        ]

    def _validate_render(self, plan: ConversionPlan, result: PlanRenderResult) -> list[str]:
        issues: list[str] = []
        expected = {processor.processor_type for processor in plan.processors}
        rendered = set(result.rendered_processors)
        missing = expected - rendered
        if missing:
            issues.append(f"Processors not rendered: {sorted(missing)}")

        if len(result.rendered_processors) != len(plan.processors):
            issues.append(
                f"Processor count mismatch: planned={len(plan.processors)} rendered={len(result.rendered_processors)}"
            )

        xml_text = "\n".join(result.xml_lines)
        for processor in plan.processors:
            if processor.config_ref and processor.config_ref not in xml_text:
                if processor.processor_type not in {"set-variable", "choice", "logger", "raise-error", "ee:transform"}:
                    issues.append(f"Missing config-ref '{processor.config_ref}' for {processor.processor_type}")

        for namespace in plan.namespaces:
            key = f"xmlns:{namespace.prefix}"
            if namespace.namespace_url and key not in result.namespaces:
                issues.append(f"Namespace '{namespace.prefix}' not collected from plan")

        for config in plan.global_configurations:
            if config.config_ref and config.config_ref not in xml_text and config.dedupe_key not in xml_text:
                issues.append(f"Global config ref '{config.config_ref}' not referenced in rendered XML")

        return issues

    def _enrich_processor(self, processor: PlannedProcessor, plan: ConversionPlan) -> PlannedProcessor:
        meta = dict(processor.metadata or {})
        if plan.metadata.get("mule_transaction_action"):
            meta.setdefault("transactionalAction", plan.metadata["mule_transaction_action"])
        if meta == (processor.metadata or {}):
            return processor
        return processor.model_copy(update={"metadata": meta})
