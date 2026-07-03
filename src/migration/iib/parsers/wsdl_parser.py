from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from migration.iib.ir.iib_ir_models import Service, ServiceOperation


class WSDLParser:
    namespaces = {
        "wsdl": "http://schemas.xmlsoap.org/wsdl/",
        "soap": "http://schemas.xmlsoap.org/wsdl/soap/",
        "xsd": "http://www.w3.org/2001/XMLSchema",
    }

    def parse(self, path: Path) -> list[Service]:
        root = ET.parse(path).getroot()
        target_namespace = root.attrib.get("targetNamespace")
        messages = self._messages(root)
        port_type_operations = self._port_type_operations(root, messages)
        bindings = self._bindings(root)
        schemas = self._schemas(root)

        services: list[Service] = []
        for service_element in root.findall("wsdl:service", self.namespaces):
            services.append(
                Service(
                    name=service_element.attrib.get("name", path.stem),
                    namespace=target_namespace,
                    operations=port_type_operations,
                    bindings=bindings,
                    ports=self._ports(service_element),
                    schemas=schemas,
                    source_file=str(path),
                )
            )
        if not services and port_type_operations:
            services.append(
                Service(
                    name=path.stem,
                    namespace=target_namespace,
                    operations=port_type_operations,
                    bindings=bindings,
                    schemas=schemas,
                    source_file=str(path),
                )
            )
        return services

    def _messages(self, root: ET.Element) -> dict[str, str]:
        result: dict[str, str] = {}
        for message in root.findall("wsdl:message", self.namespaces):
            name = message.attrib.get("name")
            part = message.find("wsdl:part", self.namespaces)
            if name and part is not None:
                result[name] = part.attrib.get("element") or part.attrib.get("type", "")
        return result

    def _port_type_operations(self, root: ET.Element, messages: dict[str, str]) -> list[ServiceOperation]:
        operations: list[ServiceOperation] = []
        for operation in root.findall(".//wsdl:portType/wsdl:operation", self.namespaces):
            name = operation.attrib.get("name")
            if not name:
                continue
            input_message = self._message_ref(operation.find("wsdl:input", self.namespaces), messages)
            output_message = self._message_ref(operation.find("wsdl:output", self.namespaces), messages)
            faults = [self._message_ref(fault, messages) or fault.attrib.get("name", "") for fault in operation.findall("wsdl:fault", self.namespaces)]
            operations.append(ServiceOperation(name=name, input_message=input_message, output_message=output_message, faults=[fault for fault in faults if fault]))
        soap_actions = self._soap_actions(root)
        soap_headers = self._soap_headers(root)
        for operation in operations:
            operation.soap_action = soap_actions.get(operation.name)
            operation.headers = soap_headers.get(operation.name, [])
        return operations

    def _message_ref(self, element: ET.Element | None, messages: dict[str, str]) -> str | None:
        if element is None:
            return None
        ref = element.attrib.get("message", "").split(":")[-1]
        return messages.get(ref, ref or None)

    def _soap_actions(self, root: ET.Element) -> dict[str, str]:
        result: dict[str, str] = {}
        for operation in root.findall(".//wsdl:binding/wsdl:operation", self.namespaces):
            name = operation.attrib.get("name")
            soap_operation = operation.find("soap:operation", self.namespaces)
            if name and soap_operation is not None:
                result[name] = soap_operation.attrib.get("soapAction", "")
        return result

    def _bindings(self, root: ET.Element) -> list[str]:
        return [binding.attrib["name"] for binding in root.findall("wsdl:binding", self.namespaces) if "name" in binding.attrib]

    def _ports(self, service: ET.Element) -> list[str]:
        return [port.attrib["name"] for port in service.findall("wsdl:port", self.namespaces) if "name" in port.attrib]

    def _schemas(self, root: ET.Element) -> list[str]:
        schemas = []
        for schema in root.findall(".//xsd:schema", self.namespaces):
            target = schema.attrib.get("targetNamespace")
            if target:
                schemas.append(target)
        return schemas

    def _soap_headers(self, root: ET.Element) -> dict[str, list[str]]:
        result: dict[str, list[str]] = {}
        for operation in root.findall(".//wsdl:binding/wsdl:operation", self.namespaces):
            name = operation.attrib.get("name")
            if not name:
                continue
            headers = []
            for header in operation.findall(".//soap:header", self.namespaces):
                message = header.attrib.get("message") or header.attrib.get("part")
                if message:
                    headers.append(message)
            result[name] = headers
        return result
