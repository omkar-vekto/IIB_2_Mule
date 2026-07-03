from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

from migration.iib.ir.iib_ir_models import MigrationProject, ValidationErrorDetail

logger = logging.getLogger(__name__)


class ValidatorAgent:
    def validate(self, generated_files: dict[str, str], project: MigrationProject, output_path: Path | None = None) -> list[ValidationErrorDetail]:
        errors: list[ValidationErrorDetail] = []
        logger.info("[validate] Checking project structure")
        errors.extend(self._validate_project_structure(generated_files))
        logger.info("[validate] Parsing generated XML/YAML/RAML/DataWeave/JSON artifacts")
        for path, content in generated_files.items():
            if path.endswith(".xml") or path == "pom.xml":
                errors.extend(self._validate_xml(path, content))
            elif path.endswith((".yaml", ".yml")):
                errors.extend(self._validate_yaml(path, content))
            elif path.endswith(".raml"):
                errors.extend(self._validate_raml(path, content))
            elif path.endswith(".dwl"):
                errors.extend(self._validate_dataweave(path, content))
            elif path == "mule-artifact.json":
                errors.extend(self._validate_mule_artifact(path, content))
        logger.info("[validate] Checking dependencies and flow references")
        errors.extend(self._validate_dependencies(generated_files.get("pom.xml", ""), project))
        errors.extend(self._validate_flow_refs(generated_files))
        errors.extend(self._validate_connector_configs(generated_files, project))
        if output_path:
            logger.info("[validate] Checking Maven compile availability/result")
            errors.extend(self._validate_maven_compile(output_path))
        return errors

    def _validate_xml(self, path: str, content: str) -> list[ValidationErrorDetail]:
        try:
            ET.fromstring(content)
            return []
        except ET.ParseError as exc:
            return [ValidationErrorDetail(artifact=path, message=f"XML parse error: {exc}")]

    def _validate_yaml(self, path: str, content: str) -> list[ValidationErrorDetail]:
        try:
            yaml.safe_load(content)
            return []
        except yaml.YAMLError as exc:
            return [ValidationErrorDetail(artifact=path, message=f"YAML parse error: {exc}")]

    def _validate_raml(self, path: str, content: str) -> list[ValidationErrorDetail]:
        errors = []
        if not content.startswith("#%RAML 1.0"):
            errors.append(ValidationErrorDetail(artifact=path, message="RAML must start with #%RAML 1.0"))
        if path.endswith("api.raml") and "types:" not in content:
            errors.append(ValidationErrorDetail(artifact=path, message="RAML has no types section"))
        try:
            _raml_yaml_load("\n".join(line for line in content.splitlines() if not line.startswith("#%RAML")))
        except yaml.YAMLError as exc:
            errors.append(ValidationErrorDetail(artifact=path, message=f"RAML/YAML parse error: {exc}"))
        return errors

    def _validate_dataweave(self, path: str, content: str) -> list[ValidationErrorDetail]:
        errors = []
        if "%dw 2.0" not in content:
            errors.append(ValidationErrorDetail(artifact=path, message="DataWeave header is missing"))
        if content.count("{") != content.count("}"):
            errors.append(ValidationErrorDetail(artifact=path, message="DataWeave braces are unbalanced"))
        if "---" not in content:
            errors.append(ValidationErrorDetail(artifact=path, message="DataWeave body separator is missing"))
        return errors

    def _validate_dependencies(self, pom: str, project: MigrationProject) -> list[ValidationErrorDetail]:
        errors = []
        required = set()
        for connector in project.connectors:
            prefix = connector.connector_type.split(":", 1)[0]
            if prefix == "ibm-mq":
                required.add("mule-ibm-mq-connector")
            elif prefix in {"db", "file", "wsc"}:
                required.add(f"mule-{prefix}-connector")
            elif prefix == "jms":
                required.add("mule-jms-connector")
            elif prefix == "java":
                required.add("mule-java-module")
            elif prefix == "apikit-soap":
                required.add("mule-soapkit-module")
        for artifact_id in required:
            if not re.search(rf"<artifactId>{re.escape(artifact_id)}</artifactId>", pom):
                errors.append(ValidationErrorDetail(artifact="pom.xml", message=f"Missing dependency {artifact_id}"))
        return errors

    def _validate_project_structure(self, generated_files: dict[str, str]) -> list[ValidationErrorDetail]:
        required = {
            "pom.xml",
            "mule-artifact.json",
            "src/main/mule/global-config.xml",
            "src/main/mule/error-handlers.xml",
            "src/main/resources/application.yaml",
            "src/main/resources/dev.yaml",
            "src/main/resources/qa.yaml",
            "src/main/resources/prod.yaml",
            "src/main/resources/api/api.raml",
            "src/main/resources/dwl/transformations.dwl",
        }
        errors = [
            ValidationErrorDetail(artifact=path, message=f"Missing required generated artifact {path}")
            for path in sorted(required - set(generated_files))
        ]
        if not self._flow_files(generated_files):
            errors.append(
                ValidationErrorDetail(
                    artifact="src/main/mule/flows",
                    message="Missing required generated Mule flow XML artifact",
                )
            )
        return errors

    def _validate_mule_artifact(self, path: str, content: str) -> list[ValidationErrorDetail]:
        try:
            artifact = json.loads(content)
        except json.JSONDecodeError as exc:
            return [ValidationErrorDetail(artifact=path, message=f"mule-artifact.json parse error: {exc}")]
        errors = []
        if not str(artifact.get("minMuleVersion", "")).startswith("4."):
            errors.append(ValidationErrorDetail(artifact=path, message="minMuleVersion must be Mule 4.x"))
        return errors

    def _validate_flow_refs(self, generated_files: dict[str, str]) -> list[ValidationErrorDetail]:
        flow_files = self._flow_files(generated_files)
        if not flow_files:
            return []
        roots: dict[str, ET.Element] = {}
        for path, flow_xml in flow_files.items():
            try:
                roots[path] = ET.fromstring(flow_xml)
            except ET.ParseError:
                continue

        flow_names = {
            element.attrib.get("name")
            for root in roots.values()
            for element in root.iter()
            if element.tag.endswith("flow") or element.tag.endswith("sub-flow")
        }
        errors = []
        for path, root in roots.items():
            for element in root.iter():
                if element.tag.endswith("flow-ref"):
                    ref = element.attrib.get("name")
                    if ref and ref not in flow_names:
                        errors.append(ValidationErrorDetail(artifact=path, message=f"Broken flow-ref: {ref}"))
        return errors

    def _validate_connector_configs(self, generated_files: dict[str, str], project: MigrationProject) -> list[ValidationErrorDetail]:
        global_config = generated_files.get("src/main/mule/global-config.xml", "")
        flow_xml = "\n".join(self._flow_files(generated_files).values())
        errors = []
        for config_ref in re.findall(r'config-ref="([^"]+)"', flow_xml):
            if f'name="{config_ref}"' not in global_config:
                errors.append(ValidationErrorDetail(artifact="src/main/mule/flows", message=f"Missing global config for {config_ref}"))
        if project.services and "wsc:config" not in global_config:
            errors.append(ValidationErrorDetail(artifact="src/main/mule/global-config.xml", message="SOAP services require wsc:config"))
        return errors

    def _flow_files(self, generated_files: dict[str, str]) -> dict[str, str]:
        return {
            path: content
            for path, content in generated_files.items()
            if path.startswith("src/main/mule/flows/") and path.endswith(".xml")
        }

    def _validate_maven_compile(self, output_path: Path) -> list[ValidationErrorDetail]:
        maven = shutil.which("mvn") or shutil.which("mvn.cmd")
        if not maven or not (output_path / "pom.xml").exists():
            return []
        try:
            result = subprocess.run(
                [maven, "clean", "compile", "-B"],
                cwd=str(output_path),
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
        except FileNotFoundError:
            return []
        except subprocess.TimeoutExpired:
            return [ValidationErrorDetail(artifact="pom.xml", message="Maven compile timed out")]
        if result.returncode == 0:
            return []
        output = result.stdout + "\n" + result.stderr
        messages = [line for line in output.splitlines() if "[ERROR]" in line][:10]
        return [ValidationErrorDetail(artifact="pom.xml", message="Maven compile failed: " + " | ".join(messages or ["unknown error"]))]


class _RAMLYAMLLoader(yaml.SafeLoader):
    pass


def _raml_include(loader: _RAMLYAMLLoader, node: yaml.Node) -> str:
    return loader.construct_scalar(node)


_RAMLYAMLLoader.add_constructor("!include", _raml_include)


def _raml_yaml_load(content: str) -> object:
    return yaml.load(content, Loader=_RAMLYAMLLoader)
