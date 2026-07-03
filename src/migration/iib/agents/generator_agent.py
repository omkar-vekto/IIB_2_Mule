from __future__ import annotations

import logging
from pathlib import Path

from core.executor.parallel_executor import ParallelExecutor
from core.llm.llm_client import LLMClient
from migration.iib.generators.dataweave_generator import DataWeaveGenerator
from migration.iib.generators.error_handler_generator import ErrorHandlerGenerator
from migration.iib.generators.global_config_generator import GlobalConfigGenerator
from migration.iib.generators.mule_xml_generator import MuleXMLGenerator
from migration.iib.generators.pom_generator import PomGenerator as POMGenerator
from migration.iib.generators.project_scaffolder import MuleProjectScaffolder
from migration.iib.generators.raml_generator import RAMLGenerator
from migration.iib.generators.yaml_generator import YAMLGenerator
from migration.iib.ir.iib_ir_models import MigrationProject, Node, NodeKind

logger = logging.getLogger(__name__)


class GeneratorAgent:
    def __init__(self, llm_client: LLMClient | None = None, parallelism: int = 5) -> None:
        self.llm_client = llm_client or LLMClient()
        self.executor = ParallelExecutor(parallelism)
        self.scaffolder = MuleProjectScaffolder()
        self.global_config = GlobalConfigGenerator()
        self.error_handlers = ErrorHandlerGenerator()
        self.mule_xml = MuleXMLGenerator()
        self.dataweave = DataWeaveGenerator()
        self.raml = RAMLGenerator()
        self.pom = POMGenerator()
        self.yaml = YAMLGenerator()

    async def generate(self, project: MigrationProject, output_path: Path, design: dict[str, object] | None = None) -> dict[str, str]:
        logger.info("[generate] Scaffolding Mule project at %s", output_path)
        generated = self.scaffolder.scaffold(output_path, project)

        async def mule_xml() -> tuple[str, str]:
            logger.info("[generate] Preparing Mule flow XML bundle")
            return "__mule_flow_bundle__", ""

        async def global_config() -> tuple[str, str]:
            logger.info("[generate] Generating global-config.xml")
            return "src/main/mule/global-config.xml", self.global_config.generate(project)

        async def error_handlers() -> tuple[str, str]:
            logger.info("[generate] Generating error-handlers.xml")
            return "src/main/mule/error-handlers.xml", self.error_handlers.generate(project)

        async def dataweave() -> tuple[str, str]:
            logger.info("[generate] Generating DataWeave transformations")
            return "src/main/resources/dwl/transformations.dwl", self.dataweave.generate(project)

        async def raml() -> tuple[str, str]:
            logger.info("[generate] Preparing RAML/API artifacts")
            return "__raml_bundle__", ""

        async def yaml() -> tuple[str, str]:
            logger.info("[generate] Generating application.yaml")
            return "src/main/resources/application.yaml", self.yaml.generate(project)

        async def pom() -> tuple[str, str]:
            logger.info("[generate] Generating pom.xml")
            return "pom.xml", self.pom.generate(project)

        results = await self.executor.run([global_config, error_handlers, mule_xml, dataweave, raml, yaml, pom])
        generated.update(dict(results))
        generated.pop("__mule_flow_bundle__", None)
        flow_artifacts = self.mule_xml.generate_artifacts(project)
        for path in sorted(flow_artifacts):
            logger.info("[generate] Generated Mule flow artifact: %s", path)
        generated.update(flow_artifacts)
        for dwl_name, content in self.mule_xml.dwl_artifacts.items():
            generated[f"src/main/resources/dwl/{dwl_name}"] = content
        generated["MIGRATION_TRANSPORT_LINKS.md"] = self._transport_linkage_report(project)
        generated["mule-artifact.json"] = self.scaffolder.mule_artifact_for_configs(self._mule_configs(generated))
        generated.pop("__raml_bundle__", None)
        raml_artifacts = self.raml.generate_artifacts(project)
        logger.info("[generate] Generated %s RAML/API artifact(s)", len(raml_artifacts))
        generated.update(raml_artifacts)
        self._remove_stale_merged_flow(output_path, generated)
        logger.info("[generate] Writing %s generated artifact(s)", len(generated))
        self._write(output_path, generated)
        copied = self._copy_source_assets(project, output_path)
        if copied:
            logger.info("[generate] Copied %s source/support artifact(s)", len(copied))
        generated.update(copied)
        return generated

    def _write(self, output_path: Path, generated: dict[str, str]) -> None:
        output_path.mkdir(parents=True, exist_ok=True)
        for relative_path, content in generated.items():
            path = output_path / relative_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

    def _copy_source_assets(self, project: MigrationProject, output_path: Path) -> dict[str, str]:
        import shutil

        copied: dict[str, str] = {}
        for schema in project.schemas:
            if schema.source_file:
                source = Path(schema.source_file)
                if source.exists():
                    target = output_path / "src/main/resources/schemas" / source.name
                    shutil.copy2(source, target)
                    copied[str(target.relative_to(output_path)).replace("\\", "/")] = target.read_text(encoding="utf-8", errors="ignore")
        for service in project.services:
            if service.source_file:
                source = Path(service.source_file)
                if source.exists():
                    target = output_path / "src/main/resources/api/wsdl" / source.name
                    shutil.copy2(source, target)
                    copied[str(target.relative_to(output_path)).replace("\\", "/")] = target.read_text(encoding="utf-8", errors="ignore")
        remediation_lines: list[str] = []
        for asset in project.java_assets:
            source = Path(asset.source_file)
            if source.suffix.lower() == ".java" and source.exists():
                package_dir = Path(*(asset.package.split("."))) if asset.package else Path()
                target = output_path / "src/main/java" / package_dir / source.name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                copied[str(target.relative_to(output_path)).replace("\\", "/")] = target.read_text(encoding="utf-8", errors="ignore")
            elif source.suffix.lower() == ".jar" and source.exists():
                target = output_path / "lib" / source.name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                copied[str(target.relative_to(output_path)).replace("\\", "/")] = ""
            if asset.remediation_notes:
                remediation_lines.append(f"{asset.source_file}")
                remediation_lines.extend(f"- {note}" for note in asset.remediation_notes)
        if remediation_lines:
            report = "\n".join(["# JavaCompute Manual Remediation Report", "", *remediation_lines, ""]) 
            path = output_path / "JAVA_COMPUTE_REMEDIATION.md"
            path.write_text(report, encoding="utf-8")
            copied["JAVA_COMPUTE_REMEDIATION.md"] = report
        return copied

    def _mule_configs(self, generated: dict[str, str]) -> list[str]:
        config_paths = ["global-config.xml", "error-handlers.xml"]
        flow_paths = sorted(
            path.removeprefix("src/main/mule/")
            for path in generated
            if path.startswith("src/main/mule/flows/") and path.endswith(".xml")
        )
        return [*config_paths, *flow_paths]

    def _transport_linkage_report(self, project: MigrationProject) -> str:
        producers: dict[tuple[str, str], list[str]] = {}
        consumers: dict[tuple[str, str], list[str]] = {}

        for flow in [*project.flows, *project.subflows]:
            for node in flow.nodes:
                endpoint = self._transport_endpoint(node)
                if not endpoint:
                    continue
                key, role = endpoint
                item = f"{flow.name} / {node.name}"
                if role == "producer":
                    producers.setdefault(key, []).append(item)
                else:
                    consumers.setdefault(key, []).append(item)

        keys = sorted(set(producers) | set(consumers))
        lines = [
            "# Migration Transport Links",
            "",
            "Project-wide transport registry generated from IIB/ACE nodes. Use this to verify queue, endpoint, and file-based cross-flow semantics after conversion.",
            "",
            "| Kind | Name | Producers | Consumers | Status |",
            "|---|---|---|---|---|",
        ]
        if not keys:
            lines.append("| - | - | - | - | No transport endpoints found |")
            return "\n".join(lines) + "\n"

        for kind, name in keys:
            producer_text = "<br>".join(sorted(producers.get((kind, name), []))) or "-"
            consumer_text = "<br>".join(sorted(consumers.get((kind, name), []))) or "-"
            status = "linked" if producers.get((kind, name)) and consumers.get((kind, name)) else "review"
            lines.append(f"| {kind} | `{name}` | {producer_text} | {consumer_text} | {status} |")
        return "\n".join(lines) + "\n"

    def _transport_endpoint(self, node: Node) -> tuple[tuple[str, str], str] | None:
        cfg = node.configuration or {}
        if node.kind == NodeKind.MQ_INPUT:
            return (("MQ", str(cfg.get("queueName") or cfg.get("queue") or "${ibmmq.queue.input}")), "consumer")
        if node.kind == NodeKind.MQ_OUTPUT:
            return (("MQ", str(cfg.get("queueName") or cfg.get("destinationQueue") or "${ibmmq.queue.output}")), "producer")
        if node.kind == NodeKind.JMS_INPUT:
            return (("JMS", str(cfg.get("destination") or cfg.get("jmsDestination") or "${jms.destination}")), "consumer")
        if node.kind == NodeKind.JMS_OUTPUT:
            return (("JMS", str(cfg.get("destination") or cfg.get("jmsDestination") or "${jms.destination}")), "producer")
        if node.kind == NodeKind.HTTP_INPUT:
            return (("HTTP", str(cfg.get("path") or cfg.get("urlSpecifier") or "/*")), "consumer")
        if node.kind == NodeKind.HTTP_REQUEST:
            return (("HTTP", str(cfg.get("path") or cfg.get("url") or "/")), "producer")
        if node.kind == NodeKind.FILE_INPUT:
            return (("FILE", str(cfg.get("inputDirectory") or "${file.workingDir}")), "consumer")
        if node.kind == NodeKind.FILE_OUTPUT:
            return (("FILE", str(cfg.get("outputDirectory") or "${file.outputDir}")), "producer")
        return None

    def _remove_stale_merged_flow(self, output_path: Path, generated: dict[str, str]) -> None:
        stale_path = output_path / "src/main/mule/flows/application.xml"
        if "src/main/mule/flows/application.xml" not in generated and stale_path.exists():
            stale_path.unlink()
