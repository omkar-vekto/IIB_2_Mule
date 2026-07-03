from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from migration.iib.ir.iib_ir_models import Schema, SchemaField


class XSDParser:
    xsd_ns = "{http://www.w3.org/2001/XMLSchema}"

    def parse(self, path: Path) -> list[Schema]:
        namespaces = self._namespaces(path)
        root = ET.parse(path).getroot()
        schemas: list[Schema] = []
        for complex_type in root.findall(f".//{self.xsd_ns}complexType"):
            name = complex_type.attrib.get("name")
            if not name:
                continue
            schemas.append(
                Schema(
                    name=name,
                    fields=self._fields(complex_type),
                    source_file=str(path),
                    restrictions=self._type_metadata(complex_type, namespaces),
                )
            )
        for simple_type in root.findall(f".//{self.xsd_ns}simpleType"):
            name = simple_type.attrib.get("name")
            if not name:
                continue
            restrictions = self._restrictions(simple_type)
            schemas.append(Schema(name=name, schema_type="simple", restrictions=restrictions, source_file=str(path)))
        for element in root.findall(f"./{self.xsd_ns}element"):
            name = element.attrib.get("name")
            if name and not any(schema.name == name for schema in schemas):
                fields = self._inline_fields(element)
                schemas.append(
                    Schema(
                        name=name,
                        fields=fields or [self._field_from_element(element)],
                        source_file=str(path),
                        restrictions=self._element_metadata(root, element, namespaces),
                    )
                )
        return schemas

    def _fields(self, complex_type: ET.Element) -> list[SchemaField]:
        fields = []
        for container_name in ("sequence", "choice", "all"):
            for container in complex_type.findall(f".//{self.xsd_ns}{container_name}"):
                for element in container.findall(f"{self.xsd_ns}element"):
                    field = self._field_from_element(element)
                    field.attributes["container"] = container_name
                    fields.append(field)
        for attribute in complex_type.findall(f".//{self.xsd_ns}attribute"):
            name = attribute.attrib.get("name")
            if name:
                fields.append(
                    SchemaField(
                        name=name,
                        data_type=self._xsd_type(attribute.attrib.get("type")),
                        required=attribute.attrib.get("use") == "required",
                        attributes={"attribute": True},
                    )
                )
        return fields

    def _field_from_element(self, element: ET.Element) -> SchemaField:
        max_occurs = element.attrib.get("maxOccurs", "1")
        inline_type = element.find(f"{self.xsd_ns}complexType") or element.find(f"{self.xsd_ns}simpleType")
        data_type = self._xsd_type(element.attrib.get("type") or element.attrib.get("ref"))
        if inline_type is not None:
            data_type = "object" if inline_type.tag.endswith("complexType") else self._xsd_type(self._restrictions(inline_type).get("base"))
        return SchemaField(
            name=element.attrib.get("name") or element.attrib.get("ref", "value"),
            data_type=data_type,
            required=element.attrib.get("minOccurs", "1") not in {"0", "false"},
            repeated=max_occurs == "unbounded" or max_occurs.isdigit() and int(max_occurs) > 1,
            attributes={key: value for key, value in element.attrib.items() if key not in {"name", "type"}},
        )

    def _restrictions(self, simple_type: ET.Element) -> dict[str, str | list[str]]:
        restriction = simple_type.find(f".//{self.xsd_ns}restriction")
        if restriction is None:
            return {}
        result: dict[str, str | list[str]] = {"base": self._xsd_type(restriction.attrib.get("base"))}
        enums = [enum.attrib["value"] for enum in restriction.findall(f"{self.xsd_ns}enumeration") if "value" in enum.attrib]
        if enums:
            result["enum"] = enums
        for child in restriction:
            local = child.tag.rsplit("}", 1)[-1]
            if local != "enumeration" and "value" in child.attrib:
                result[local] = child.attrib["value"]
        return result

    def _xsd_type(self, raw: str | None) -> str:
        if not raw:
            return "string"
        simple = raw.split(":")[-1]
        return {
            "string": "string",
            "boolean": "boolean",
            "int": "integer",
            "integer": "integer",
            "long": "integer",
            "decimal": "number",
            "double": "number",
            "float": "number",
            "date": "date-only",
            "dateTime": "datetime",
        }.get(simple, simple)

    def _inline_fields(self, element: ET.Element) -> list[SchemaField]:
        complex_type = element.find(f"{self.xsd_ns}complexType")
        if complex_type is None:
            return []
        return self._fields(complex_type)

    def _element_metadata(self, root: ET.Element, element: ET.Element, namespaces: dict[str, str]) -> dict[str, object]:
        metadata = self._type_metadata(element, namespaces)
        metadata["imports"] = [item.attrib for item in root.findall(f"{self.xsd_ns}import")]
        metadata["includes"] = [item.attrib for item in root.findall(f"{self.xsd_ns}include")]
        metadata["targetNamespace"] = root.attrib.get("targetNamespace")
        metadata["nillable"] = element.attrib.get("nillable") == "true"
        return metadata

    def _type_metadata(self, element: ET.Element, namespaces: dict[str, str]) -> dict[str, object]:
        metadata: dict[str, object] = {"namespaces": namespaces}
        extension = element.find(f".//{self.xsd_ns}extension")
        restriction = element.find(f".//{self.xsd_ns}restriction")
        if extension is not None:
            metadata["extension"] = extension.attrib.get("base")
        if restriction is not None:
            metadata["restriction"] = restriction.attrib.get("base")
        return metadata

    def _namespaces(self, path: Path) -> dict[str, str]:
        namespaces: dict[str, str] = {}
        try:
            for _, namespace in ET.iterparse(path, events=("start-ns",)):
                prefix, uri = namespace
                namespaces[prefix or "default"] = uri
        except ET.ParseError:
            return namespaces
        return namespaces
