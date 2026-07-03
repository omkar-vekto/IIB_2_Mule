from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from migration.iib.ir.iib_ir_models import Connection, Coordinates, Flow, Node, NodeCategory, NodeKind, Terminal


IIB_NODE_ALIASES = {
    "ComIbmMQInputNode": NodeKind.MQ_INPUT,
    "ComIbmMQOutputNode": NodeKind.MQ_OUTPUT,
    "ComIbmMQGetNode": NodeKind.MQ_GET,
    "ComIbmJMSInputNode": NodeKind.JMS_INPUT,
    "ComIbmJMSOutputNode": NodeKind.JMS_OUTPUT,
    "ComIbmWSInputNode": NodeKind.HTTP_INPUT,
    "ComIbmWSReplyNode": NodeKind.HTTP_REPLY,
    "ComIbmWSRequestNode": NodeKind.HTTP_REQUEST,
    "ComIbmComputeNode": NodeKind.COMPUTE,
    "ComIbmMappingNode": NodeKind.MAPPING,
    "ComIbmXSLTransformNode": NodeKind.XSL_TRANSFORM,
    "ComIbmResetContentDescriptorNode": NodeKind.RESET_CONTENT_DESCRIPTOR,
    "ComIbmFilterNode": NodeKind.FILTER,
    "ComIbmRouteNode": NodeKind.ROUTE,
    "ComIbmRouteToLabelNode": NodeKind.ROUTE_TO_LABEL,
    "ComIbmLabelNode": NodeKind.LABEL,
    "ComIbmCollectorNode": NodeKind.COLLECTOR,
    "ComIbmAggregateControlNode": NodeKind.AGGREGATE_CONTROL,
    "ComIbmAggregateRequestNode": NodeKind.AGGREGATE_REQUEST,
    "ComIbmAggregateReplyNode": NodeKind.AGGREGATE_REPLY,
    "ComIbmSOAPInputNode": NodeKind.SOAP_INPUT,
    "ComIbmSOAPRequestNode": NodeKind.SOAP_REQUEST,
    "ComIbmFileInputNode": NodeKind.FILE_INPUT,
    "ComIbmFileOutputNode": NodeKind.FILE_OUTPUT,
    "ComIbmTCPIPServerInputNode": NodeKind.TCPIP_SERVER_INPUT,
    "ComIbmTCPIPClientInputNode": NodeKind.TCPIP_CLIENT_INPUT,
    "ComIbmTCPIPClientOutputNode": NodeKind.TCPIP_CLIENT_OUTPUT,
    "ComIbmCallableInputNode": NodeKind.CALLABLE_INPUT,
    "ComIbmCallableReplyNode": NodeKind.CALLABLE_REPLY,
    "ComIbmTimeoutNotificationNode": NodeKind.TIMEOUT_NOTIFICATION,
    "ComIbmDatabaseNode": NodeKind.DATABASE,
    "ComIbmJavaComputeNode": NodeKind.JAVA_COMPUTE,
    "ComIbmTraceNode": NodeKind.TRACE,
    "ComIbmThrowNode": NodeKind.THROW,
    "ComIbmTryCatchNode": NodeKind.TRY_CATCH,
    "ComIbmSOAPReplyNode": NodeKind.SOAP_REPLY,
    "ComIbmKafkaConsumerNode": NodeKind.KAFKA_CONSUMER,
    "ComIbmKafkaProducerNode": NodeKind.KAFKA_PRODUCER,
    "ComIbmMQTTSubscribeNode": NodeKind.MQTT_SUBSCRIBE,
    "ComIbmMQTTPublishNode": NodeKind.MQTT_PUBLISH,
    "ComIbmSecurityPEPNode": NodeKind.SECURITY_PEP,
    "ComIbmFlowOrderNode": NodeKind.FLOW_ORDER,
    "ComIbmDotNETComputeNode": NodeKind.DOT_NET_COMPUTE,
    # Shorthand class names (used in some msgflow formats)
    "MQInputNode": NodeKind.MQ_INPUT,
    "MQOutputNode": NodeKind.MQ_OUTPUT,
    "HTTPInputNode": NodeKind.HTTP_INPUT,
    "HTTPReplyNode": NodeKind.HTTP_REPLY,
    "SOAPInputNode": NodeKind.SOAP_INPUT,
    "SOAPReplyNode": NodeKind.SOAP_REPLY,
    "ComputeNode": NodeKind.COMPUTE,
    "DatabaseNode": NodeKind.DATABASE,
}


class MsgflowParser:
    supported_kinds = {
        "MQInput": NodeKind.MQ_INPUT,
        "MQOutput": NodeKind.MQ_OUTPUT,
        "MQGet": NodeKind.MQ_GET,
        "JMSInput": NodeKind.JMS_INPUT,
        "JMSOutput": NodeKind.JMS_OUTPUT,
        "HTTPInput": NodeKind.HTTP_INPUT,
        "HTTPReply": NodeKind.HTTP_REPLY,
        "HTTPRequest": NodeKind.HTTP_REQUEST,
        "Compute": NodeKind.COMPUTE,
        "ComputeNode": NodeKind.COMPUTE,
        "Mapping": NodeKind.MAPPING,
        "MappingNode": NodeKind.MAPPING,
        "XSLTransform": NodeKind.XSL_TRANSFORM,
        "ResetContentDescriptor": NodeKind.RESET_CONTENT_DESCRIPTOR,
        "Filter": NodeKind.FILTER,
        "Route": NodeKind.ROUTE,
        "RouteToLabel": NodeKind.ROUTE_TO_LABEL,
        "Label": NodeKind.LABEL,
        "Collector": NodeKind.COLLECTOR,
        "AggregateControl": NodeKind.AGGREGATE_CONTROL,
        "AggregateRequest": NodeKind.AGGREGATE_REQUEST,
        "AggregateReply": NodeKind.AGGREGATE_REPLY,
        "SOAPInput": NodeKind.SOAP_INPUT,
        "SOAPRequest": NodeKind.SOAP_REQUEST,
        "FileInput": NodeKind.FILE_INPUT,
        "FileOutput": NodeKind.FILE_OUTPUT,
        "TCPIPServerInput": NodeKind.TCPIP_SERVER_INPUT,
        "TCPIPClientInput": NodeKind.TCPIP_CLIENT_INPUT,
        "TCPIPClientOutput": NodeKind.TCPIP_CLIENT_OUTPUT,
        "CallableInput": NodeKind.CALLABLE_INPUT,
        "CallableReply": NodeKind.CALLABLE_REPLY,
        "TimeoutNotification": NodeKind.TIMEOUT_NOTIFICATION,
        "Database": NodeKind.DATABASE,
        "JavaCompute": NodeKind.JAVA_COMPUTE,
        "Trace": NodeKind.TRACE,
        "Throw": NodeKind.THROW,
        "TryCatch": NodeKind.TRY_CATCH,
        "Subflow": NodeKind.SUBFLOW,
    }

    def parse(self, path: Path) -> Flow:
        root = ET.parse(path).getroot()
        flow = Flow(name=self._flow_name(root, path), source_file=str(path))
        node_by_raw_ref: dict[str, str] = {}

        for element in root.iter():
            if not self._looks_like_node(element):
                continue
            node = self._node_from_element(element, path)
            if any(existing.id == node.id for existing in flow.nodes):
                continue
            flow.nodes.append(node)
            for ref in self._node_refs(element, node):
                node_by_raw_ref[ref] = node.id

        for element in root.iter():
            connection = self._connection_from_element(element, node_by_raw_ref)
            if connection:
                flow.connections.append(connection)
                if self._terminal_role(connection.source_terminal) in {"failure", "catch", "error"} or self._terminal_role(connection.target_terminal) in {
                    "failure",
                    "catch",
                    "error",
                }:
                    flow.error_routes.append(connection)

        return flow

    def _flow_name(self, root: ET.Element, path: Path) -> str:
        for key in ("name", "label", "flowName"):
            if root.attrib.get(key):
                return root.attrib[key]
        return path.stem

    def _looks_like_node(self, element: ET.Element) -> bool:
        local = self._local_name(element.tag)
        raw_type = self._raw_type(element)
        if local.lower() not in {"nodes", "node"}:
            return False
        if not raw_type:
            return False
        return self._kind_from_values(local, raw_type) != NodeKind.UNKNOWN

    def _node_from_element(self, element: ET.Element, path: Path) -> Node:
        node_id = self._first_attr(element, "id", "xmi:id", "{http://www.omg.org/XMI}id") or self._stable_id(element)
        name = self._node_display_name(element) or node_id
        kind = self._kind_from_values(self._local_name(element.tag), self._raw_type(element), name)
        terminal_details = self._terminal_details(element)
        terminals = [terminal.name for terminal in terminal_details]
        properties = self._clean_attributes(element)
        return Node(
            id=node_id,
            name=name,
            kind=kind,
            category=self._category(kind),
            terminals=terminals or self._default_terminals(kind),
            terminal_details=terminal_details,
            input_terminal=self._first_terminal(terminals, ("in", "input")) or "in",
            output_terminal=self._first_terminal(terminals, ("out", "output")) or "out",
            failure_terminal=self._first_terminal(terminals, ("failure", "catch", "error")) or "failure",
            coordinates=self._coordinates(properties),
            properties=properties,
            configuration=self._configuration(properties),
            source_file=str(path),
        )

    def _connection_from_element(self, element: ET.Element, node_refs: dict[str, str]) -> Connection | None:
        local = self._local_name(element.tag).lower()
        if not any(token in local for token in ("connection", "wire", "edge")):
            return None
        source = self._first_attr(element, "sourceNode", "source", "sourceNodeId", "sourceTerminal.node", "from")
        target = self._first_attr(element, "targetNode", "target", "targetNodeId", "targetTerminal.node", "to")
        source_terminal = self._first_attr(element, "sourceTerminalName", "sourceTerminal", "terminalName", "fromTerminal") or "out"
        target_terminal = self._first_attr(element, "targetTerminalName", "targetTerminal", "toTerminal") or "in"
        if not source or not target:
            refs = re.findall(r"[@#/]?([\w.-]+)", " ".join(element.attrib.values()))
            if len(refs) >= 2:
                source, target = refs[0], refs[1]
        if not source or not target:
            return None
        return Connection(
            source_node=node_refs.get(source, source),
            source_terminal=source_terminal,
            target_node=node_refs.get(target, target),
            target_terminal=target_terminal,
            properties=self._clean_attributes(element),
        )

    def _kind_from_values(self, *values: str | None) -> NodeKind:
        for value in values:
            if not value:
                continue
            normalized = re.sub(r"[^A-Za-z]", "", value)
            for alias, kind in IIB_NODE_ALIASES.items():
                if alias.lower() in normalized.lower():
                    return kind
            for alias, kind in self.supported_kinds.items():
                if alias.lower() in normalized.lower():
                    return kind
        return NodeKind.UNKNOWN

    def _raw_type(self, element: ET.Element) -> str | None:
        return self._first_attr(element, "type", "xmi:type", "{http://www.omg.org/XMI}type")

    def _terminals(self, element: ET.Element) -> list[str]:
        return [terminal.name for terminal in self._terminal_details(element)]

    def _terminal_details(self, element: ET.Element) -> list[Terminal]:
        terminals: list[Terminal] = []
        for child in element:
            local = self._local_name(child.tag).lower()
            if "terminal" in local:
                name = self._first_attr(child, "name", "terminalName", "label")
                if name:
                    terminals.append(
                        Terminal(
                            name=name,
                            terminal_type=self._first_attr(child, "type", "terminalType", "direction") or "generic",
                            cardinality=self._first_attr(child, "cardinality", "maxOccurs"),
                        )
                    )
        by_name = {terminal.name: terminal for terminal in terminals}
        return [by_name[name] for name in sorted(by_name)]

    def _default_terminals(self, kind: NodeKind) -> list[str]:
        if kind in {NodeKind.FILTER, NodeKind.ROUTE}:
            return ["in", "true", "false", "failure"]
        if kind == NodeKind.TRY_CATCH:
            return ["in", "try", "catch", "failure"]
        if kind in {NodeKind.ROUTE_TO_LABEL, NodeKind.LABEL}:
            return ["in", "out"]
        if kind in {NodeKind.HTTP_REPLY, NodeKind.MQ_OUTPUT, NodeKind.FILE_OUTPUT, NodeKind.THROW}:
            return ["in", "failure"]
        return ["in", "out", "failure"]

    def _category(self, kind: NodeKind) -> NodeCategory:
        if kind in {
            NodeKind.MQ_INPUT,
            NodeKind.JMS_INPUT,
            NodeKind.HTTP_INPUT,
            NodeKind.SOAP_INPUT,
            NodeKind.FILE_INPUT,
            NodeKind.TCPIP_SERVER_INPUT,
            NodeKind.TCPIP_CLIENT_INPUT,
            NodeKind.CALLABLE_INPUT,
            NodeKind.TIMEOUT_NOTIFICATION,
        }:
            return NodeCategory.INPUT
        if kind in {
            NodeKind.MQ_OUTPUT,
            NodeKind.JMS_OUTPUT,
            NodeKind.HTTP_REPLY,
            NodeKind.HTTP_REQUEST,
            NodeKind.SOAP_REQUEST,
            NodeKind.FILE_OUTPUT,
            NodeKind.TCPIP_CLIENT_OUTPUT,
            NodeKind.CALLABLE_REPLY,
        }:
            return NodeCategory.OUTPUT
        if kind in {
            NodeKind.COMPUTE,
            NodeKind.JAVA_COMPUTE,
            NodeKind.MAPPING,
            NodeKind.XSL_TRANSFORM,
            NodeKind.RESET_CONTENT_DESCRIPTOR,
        }:
            return NodeCategory.TRANSFORMATION
        if kind in {
            NodeKind.FILTER,
            NodeKind.ROUTE,
            NodeKind.ROUTE_TO_LABEL,
            NodeKind.LABEL,
            NodeKind.COLLECTOR,
            NodeKind.AGGREGATE_CONTROL,
            NodeKind.AGGREGATE_REQUEST,
            NodeKind.AGGREGATE_REPLY,
            NodeKind.SUBFLOW,
        }:
            return NodeCategory.ROUTING
        if kind in {NodeKind.THROW, NodeKind.TRY_CATCH, NodeKind.TRACE}:
            return NodeCategory.ERROR
        if kind in {NodeKind.DATABASE, NodeKind.MQ_GET}:
            return NodeCategory.CONNECTOR
        return NodeCategory.UNKNOWN

    def _first_terminal(self, terminals: list[str], candidates: tuple[str, ...]) -> str | None:
        lowered = {terminal.lower(): terminal for terminal in terminals}
        for candidate in candidates:
            for key, terminal in lowered.items():
                if candidate in key:
                    return terminal
        return None

    def _coordinates(self, properties: dict[str, Any]) -> Coordinates | None:
        x = self._number(properties.get("x") or properties.get("locationX") or properties.get("graphicLocationX"))
        y = self._number(properties.get("y") or properties.get("locationY") or properties.get("graphicLocationY"))
        if x is None and y is None:
            return None
        return Coordinates(x=x, y=y)

    def _number(self, value: Any) -> float | None:
        if value is None:
            return None
        try:
            return float(str(value))
        except ValueError:
            return None

    def _configuration(self, properties: dict[str, Any]) -> dict[str, Any]:
        config_keys = {
            "queueName",
            "queue",
            "destinationQueue",
            "jmsDestination",
            "path",
            "urlSpecifier",
            "url",
            "dataSource",
            "schema",
            "transactionMode",
            "timeout",
            "port",
            "host",
            "computeExpression",
            "messageDomainProperty",
            "messageSetProperty",
            "filterExpression",
            "labelName",
            "callableName",
        }
        return {key: value for key, value in properties.items() if key in config_keys or key.lower().endswith("configurableproperty")}

    def _node_refs(self, element: ET.Element, node: Node) -> set[str]:
        refs = {node.id, node.name}
        refs.update(value for value in element.attrib.values() if value)
        return refs

    def _clean_attributes(self, element: ET.Element) -> dict[str, Any]:
        return {self._local_name(key): value for key, value in element.attrib.items()}

    def _first_attr(self, element: ET.Element, *keys: str) -> str | None:
        for key in keys:
            if key in element.attrib:
                return element.attrib[key]
            local_matches = [value for attr, value in element.attrib.items() if self._local_name(attr) == key]
            if local_matches:
                return local_matches[0]
        return None

    def _terminal_role(self, terminal: str) -> str:
        return terminal.rsplit(".", 1)[-1].lower()

    def _node_display_name(self, element: ET.Element) -> str | None:
        direct = self._first_attr(element, "name", "label", "nodeLabel", "description")
        if direct:
            return direct
        for child in element:
            if self._local_name(child.tag).lower() != "translation":
                continue
            translated = self._first_attr(child, "string", "key")
            if translated:
                return translated
        return None

    def _stable_id(self, element: ET.Element) -> str:
        raw = "|".join([self._local_name(element.tag), *element.attrib.values()])
        return re.sub(r"[^A-Za-z0-9_-]+", "_", raw)[:80] or "node"

    def _local_name(self, tag: str) -> str:
        return tag.rsplit("}", 1)[-1].split(":")[-1]
