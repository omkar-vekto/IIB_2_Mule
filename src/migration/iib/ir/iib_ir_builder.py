from __future__ import annotations

import logging
from pathlib import Path

from migration.iib.ir.iib_ir_models import Connector, JavaAsset, MigrationProject, NodeKind
from migration.iib.parsers.esql_parser import ESQLParser
from migration.iib.parsers.java_parser import JavaParser
from migration.iib.parsers.map_parser import MappingParser as MapParser
from migration.iib.parsers.msgflow_parser import MsgflowParser
from migration.iib.parsers.properties_parser import PropertiesParser
from migration.iib.parsers.subflow_parser import SubflowParser
from migration.iib.parsers.wsdl_parser import WSDLParser
from migration.iib.parsers.xsd_parser import XSDParser
from migration.iib.generators.esql_resolver import link_compute_nodes
from migration.iib.intelligence.project_intelligence_engine import build_project_intelligence
from migration.iib.schema.schema_migration_engine import build_schema_migration
from migration.iib.verification.verification_engine import build_verification_report

logger = logging.getLogger(__name__)


NODE_TO_CONNECTOR = {
    NodeKind.MQ_INPUT: "ibm-mq:listener",
    NodeKind.MQ_OUTPUT: "ibm-mq:publish",
    NodeKind.MQ_GET: "ibm-mq:consume",
    NodeKind.JMS_INPUT: "jms:listener",
    NodeKind.JMS_OUTPUT: "jms:publish",
    NodeKind.HTTP_INPUT: "http:listener",
    NodeKind.HTTP_REPLY: "http:response",
    NodeKind.HTTP_REQUEST: "http:request",
    NodeKind.FILE_INPUT: "file:listener",
    NodeKind.FILE_OUTPUT: "file:write",
    NodeKind.TCPIP_SERVER_INPUT: "sockets:listener",
    NodeKind.TCPIP_CLIENT_INPUT: "sockets:request",
    NodeKind.TCPIP_CLIENT_OUTPUT: "sockets:send",
    NodeKind.CALLABLE_INPUT: "vm:listener",
    NodeKind.CALLABLE_REPLY: "vm:publish",
    NodeKind.TIMEOUT_NOTIFICATION: "scheduler",
    NodeKind.DATABASE: "db:select",
    NodeKind.SOAP_INPUT: "apikit-soap:router",
    NodeKind.SOAP_REQUEST: "wsc:consume",
    NodeKind.JAVA_COMPUTE: "java:invoke-static",
    NodeKind.XSL_TRANSFORM: "ee:transform",
}


class IIBIRBuilder:
    def __init__(self) -> None:
        self.msgflow_parser = MsgflowParser()
        self.subflow_parser = SubflowParser()
        self.esql_parser = ESQLParser()
        self.map_parser = MapParser()
        self.xsd_parser = XSDParser()
        self.wsdl_parser = WSDLParser()
        self.java_parser = JavaParser()
        self.properties_parser = PropertiesParser()

    def build(self, project_path: Path) -> MigrationProject:
        project_path = project_path.resolve()
        if not project_path.exists():
            raise FileNotFoundError(f"IIB/ACE project path does not exist: {project_path}")
        project = MigrationProject.empty(project_path)
        for path in self._source_files(project_path):
            project.source_files.append(str(path))
            self._parse_file(project, path)
        self._derive_connectors(project)
        link_compute_nodes(project)
        build_project_intelligence(project)
        if project.schemas or project.services:
            build_schema_migration(project)
        build_verification_report(project)
        return project

    def _source_files(self, project_path: Path) -> list[Path]:
        if project_path.is_file():
            return [project_path]
        suffixes = {".msgflow", ".subflow", ".esql", ".map", ".xsd", ".wsdl", ".java", ".jar", ".properties", ".yaml", ".yml", ".json"}
        return sorted(path for path in project_path.rglob("*") if path.is_file() and path.suffix.lower() in suffixes)

    def _parse_file(self, project: MigrationProject, path: Path) -> None:
        try:
            suffix = path.suffix.lower()
            if suffix == ".msgflow":
                project.flows.append(self.msgflow_parser.parse(path))
            elif suffix == ".subflow":
                project.subflows.append(self.subflow_parser.parse(path))
            elif suffix == ".esql":
                project.transformations.append(self.esql_parser.parse(path))
            elif suffix == ".map":
                project.transformations.append(self.map_parser.parse(path))
            elif suffix == ".xsd":
                project.schemas.extend(self.xsd_parser.parse(path))
            elif suffix == ".wsdl":
                project.services.extend(self.wsdl_parser.parse(path))
            elif suffix == ".java":
                project.java_assets.append(JavaAsset(**self.java_parser.parse(path)))
            elif suffix == ".jar":
                project.java_assets.append(JavaAsset(source_file=str(path), jars=[str(path)]))
            elif suffix in {".properties", ".yaml", ".yml", ".json"}:
                parsed = self.properties_parser.parse(path)
                project.metadata.setdefault("properties", {})[str(path)] = parsed
                project.properties.update(self._flatten_properties(parsed, prefix=path.stem))
        except Exception as exc:
            logger.exception("Failed to parse %s", path)
            project.metadata.setdefault("parse_errors", []).append({"file": str(path), "error": str(exc)})

    def _derive_connectors(self, project: MigrationProject) -> None:
        for flow in [*project.flows, *project.subflows]:
            for node in flow.nodes:
                connector_type = NODE_TO_CONNECTOR.get(node.kind)
                if connector_type:
                    project.connectors.append(
                        Connector(
                            name=node.name,
                            connector_type=connector_type,
                            node_id=node.id,
                            properties=node.properties,
                            configuration=node.configuration,
                            security=self._security_for(node.properties),
                        )
                    )

    def _flatten_properties(self, value: object, prefix: str = "") -> dict[str, object]:
        if not isinstance(value, dict):
            return {prefix: value} if prefix else {}
        flattened: dict[str, object] = {}
        for key, item in value.items():
            child_key = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(item, dict):
                flattened.update(self._flatten_properties(item, child_key))
            else:
                flattened[child_key] = item
        return flattened

    def _security_for(self, properties: dict[str, object]) -> dict[str, object]:
        return {
            key: value
            for key, value in properties.items()
            if any(token in key.lower() for token in ("password", "secret", "credential", "keystore", "truststore", "ssl", "tls"))
        }
