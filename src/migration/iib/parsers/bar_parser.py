"""IBM Integration Bus / ACE BAR file analyzer.

A BAR file is a ZIP archive containing:
  - META-INF/broker.xml       – top-level deployment descriptor
  - ApplicationName.appzip    – nested ZIP for each application
  - LibraryName.libzip        – nested ZIP for each library
  - .msgflow / .esql / .xsd / .wsdl / .java / .jar files

BAR override format (broker.xml / properties file):
  FlowName#NodeName.PropertyName=Value
"""
from __future__ import annotations

import configparser
import io
import zipfile
from pathlib import Path
from typing import Any
import xml.etree.ElementTree as ET


class BARParser:
    """Extract metadata, properties, and overrides from an IBM BAR file."""

    def parse(self, bar_path: str | Path) -> dict[str, Any]:
        bar_path = Path(bar_path)
        if not bar_path.exists():
            raise FileNotFoundError(f"BAR file not found: {bar_path}")
        if not zipfile.is_zipfile(bar_path):
            raise ValueError(f"Not a valid BAR/ZIP file: {bar_path}")

        result: dict[str, Any] = {
            "bar_file": str(bar_path),
            "applications": [],
            "libraries": [],
            "top_level_flows": [],
            "properties": {},
            "overrides": [],
            "policies": [],
            "endpoints": [],
            "mq_configs": [],
            "environment_configs": [],
        }

        with zipfile.ZipFile(bar_path, "r") as zf:
            names = zf.namelist()

            # Parse top-level broker.xml
            if "META-INF/broker.xml" in names:
                broker_xml = zf.read("META-INF/broker.xml").decode("utf-8", errors="replace")
                result["properties"].update(self._parse_broker_xml(broker_xml))
                result["overrides"].extend(self._extract_overrides_from_xml(broker_xml))

            # Parse .properties overrides
            for name in names:
                if name.endswith(".properties") and "META-INF" not in name:
                    content = zf.read(name).decode("utf-8", errors="replace")
                    result["overrides"].extend(self._parse_properties_file(content, source=name))

            # Parse nested .appzip files (applications)
            for name in names:
                if name.endswith(".appzip"):
                    app_bytes = zf.read(name)
                    app_info = self._parse_nested_zip(app_bytes, name, "application")
                    result["applications"].append(app_info)

            # Parse nested .libzip files (libraries)
            for name in names:
                if name.endswith(".libzip"):
                    lib_bytes = zf.read(name)
                    lib_info = self._parse_nested_zip(lib_bytes, name, "library")
                    result["libraries"].append(lib_info)

            # Top-level .msgflow files (older IIB style)
            for name in names:
                if name.endswith(".msgflow"):
                    result["top_level_flows"].append(name)

        # Derive MQ configs and environment configs from overrides
        result["mq_configs"] = self._extract_mq_configs(result["overrides"])
        result["environment_configs"] = self._extract_env_configs(result["overrides"])
        result["endpoints"] = self._extract_endpoints(result["overrides"])
        result["mule_yaml_profiles"] = self._generate_mule_yaml_profiles(result)

        return result

    # ------------------------------------------------------------------
    # Nested zip
    # ------------------------------------------------------------------
    def _parse_nested_zip(self, zip_bytes: bytes, zip_name: str, zip_type: str) -> dict:
        app_name = Path(zip_name).stem
        info: dict[str, Any] = {
            "name": app_name,
            "type": zip_type,
            "source_archive": zip_name,
            "flows": [],
            "esql_modules": [],
            "schemas": [],
            "wsdl_files": [],
            "java_files": [],
            "jar_files": [],
            "properties": {},
        }
        try:
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as inner:
                for member in inner.namelist():
                    if member.endswith(".msgflow"):
                        info["flows"].append(member)
                    elif member.endswith(".esql"):
                        info["esql_modules"].append(member)
                    elif member.endswith(".xsd"):
                        info["schemas"].append(member)
                    elif member.endswith(".wsdl"):
                        info["wsdl_files"].append(member)
                    elif member.endswith(".java"):
                        info["java_files"].append(member)
                    elif member.endswith(".jar"):
                        info["jar_files"].append(member)
                    elif member == "META-INF/broker.xml":
                        broker_xml = inner.read(member).decode("utf-8", errors="replace")
                        info["properties"].update(self._parse_broker_xml(broker_xml))
        except Exception as exc:
            info["error"] = str(exc)
        return info

    # ------------------------------------------------------------------
    # broker.xml parsing
    # ------------------------------------------------------------------
    def _parse_broker_xml(self, xml_content: str) -> dict[str, str]:
        """Extract configurable properties from broker.xml."""
        props: dict[str, str] = {}
        try:
            root = ET.fromstring(xml_content)
            # broker.xml schema: <mqsibib:BrokerProperties ...> with child elements
            for elem in root.iter():
                tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
                for attr_name, attr_val in elem.attrib.items():
                    clean_attr = attr_name.split("}")[-1] if "}" in attr_name else attr_name
                    props[f"{tag}.{clean_attr}"] = attr_val
        except ET.ParseError:
            # Try as properties format
            for line in xml_content.splitlines():
                if "=" in line and not line.strip().startswith("#"):
                    key, _, value = line.partition("=")
                    props[key.strip()] = value.strip()
        return props

    def _extract_overrides_from_xml(self, xml_content: str) -> list[dict]:
        """Extract override entries from broker.xml."""
        overrides: list[dict] = []
        try:
            root = ET.fromstring(xml_content)
            for elem in root.iter():
                tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
                if "node" in tag.lower() or "flow" in tag.lower():
                    for attr, val in elem.attrib.items():
                        clean = attr.split("}")[-1] if "}" in attr else attr
                        overrides.append({
                            "node": tag,
                            "property": clean,
                            "value": val,
                            "source": "broker.xml",
                        })
        except ET.ParseError:
            pass
        return overrides

    # ------------------------------------------------------------------
    # Properties file parsing
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_properties_file(content: str, source: str = "") -> list[dict]:
        """Parse IIB override properties file.
        Format: FlowName#NodeName.PropertyName=Value
        """
        overrides: list[dict] = []
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("!"):
                continue
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip()
            # Parse FlowName#NodeName.PropertyName format
            if "#" in key:
                flow_part, _, node_prop = key.partition("#")
                if "." in node_prop:
                    node_name, _, prop_name = node_prop.partition(".")
                    overrides.append({
                        "flow": flow_part.strip(),
                        "node": node_name.strip(),
                        "property": prop_name.strip(),
                        "value": value,
                        "source": source,
                    })
            else:
                # Plain property
                overrides.append({
                    "flow": "",
                    "node": "",
                    "property": key,
                    "value": value,
                    "source": source,
                })
        return overrides

    # ------------------------------------------------------------------
    # Derived configs
    # ------------------------------------------------------------------
    def _extract_mq_configs(self, overrides: list[dict]) -> list[dict]:
        mq: dict[str, dict] = {}
        for o in overrides:
            prop = o.get("property", "")
            if prop.lower() in ("queuename", "queuemanager", "channelname", "hostname", "port"):
                key = o.get("flow", "default") + "#" + o.get("node", "default")
                if key not in mq:
                    mq[key] = {"flow": o.get("flow", ""), "node": o.get("node", "")}
                mq[key][prop] = o.get("value", "")
        return list(mq.values())

    def _extract_endpoints(self, overrides: list[dict]) -> list[dict]:
        endpoints: list[dict] = []
        for o in overrides:
            prop = o.get("property", "").lower()
            if prop in ("urlspecifier", "listenerport", "path", "hostaddress", "port"):
                endpoints.append({"flow": o.get("flow", ""), "node": o.get("node", ""), "type": prop, "value": o.get("value", "")})
        return endpoints

    def _extract_env_configs(self, overrides: list[dict]) -> list[dict]:
        env_configs = []
        for o in overrides:
            prop = o.get("property", "").lower()
            if any(x in prop for x in ("dsn", "datasource", "username", "password", "url", "server", "host")):
                env_configs.append(o)
        return env_configs

    # ------------------------------------------------------------------
    # Generate Mule YAML profiles from BAR overrides
    # ------------------------------------------------------------------
    def _generate_mule_yaml_profiles(self, bar_result: dict) -> dict[str, dict]:
        """Convert BAR overrides into environment-specific Mule YAML property maps."""
        profiles: dict[str, dict] = {"default": {}, "dev": {}, "qa": {}, "prod": {}}
        for override in bar_result.get("overrides", []):
            prop = override.get("property", "")
            value = override.get("value", "")
            node = override.get("node", "")
            # Map common IIB properties to Mule convention
            if "queueName" in prop or prop.lower() == "queuename":
                prefix = "ibmmq.queue.input" if "input" in node.lower() else "ibmmq.queue.output"
                profiles["default"][prefix] = value
            elif "queueManager" in prop or prop.lower() == "queuemanager":
                profiles["default"]["ibmmq.queueManager"] = value
            elif "channelName" in prop:
                profiles["default"]["ibmmq.channel"] = value
            elif "hostName" in prop or prop.lower() == "hostname":
                profiles["default"]["ibmmq.host"] = value
            elif "URLSpecifier" in prop or prop.lower() == "urlspecifier":
                profiles["default"]["http.listener.path"] = value
            elif "dataSourceName" in prop or "dsn" in prop.lower():
                profiles["default"]["db.url"] = value
        return profiles

    def generate_mule_yaml(self, bar_result: dict, environment: str = "dev") -> str:
        """Render a Mule YAML properties file from BAR profiles."""
        import yaml
        profile = bar_result.get("mule_yaml_profiles", {})
        merged = {**profile.get("default", {}), **profile.get(environment, {})}
        if not merged:
            merged = {"# Generated from BAR file": bar_result.get("bar_file", "")}
        return yaml.dump(merged, default_flow_style=False, allow_unicode=True)
