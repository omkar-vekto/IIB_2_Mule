"""YAML adapters for schema/API knowledge entries."""
from __future__ import annotations

from typing import Any

from migration.iib.knowledge.models.base import AutomationLevel
from migration.iib.knowledge.models.schema_knowledge import (
    DfdlMrmKnowledgeEntry,
    WSDLKnowledgeEntry,
    XSDKnowledgeEntry,
)


def xsd_knowledge_from_yaml(record: dict[str, Any]) -> XSDKnowledgeEntry:
    return XSDKnowledgeEntry(
        artifact_id=record.get("pattern", record.get("name", "")),
        display_name=record.get("name", record.get("pattern", "")),
        description=record.get("description", ""),
        schema_type=record.get("pattern", ""),
        raml_strategy=record.get("raml_strategy", ""),
        confidence=float(record.get("confidence", 0.85)),
        automation_level=AutomationLevel.PARTIAL,
        metadata=record,
    )


def wsdl_knowledge_from_yaml(record: dict[str, Any]) -> WSDLKnowledgeEntry:
    status = record.get("manual_review", False)
    return WSDLKnowledgeEntry(
        artifact_id=record.get("iib_node", record.get("name", "")),
        display_name=record.get("iib_node", record.get("name", "")),
        description=record.get("description", ""),
        service_pattern=record.get("iib_node", ""),
        mule_connector=record.get("mule_connector", ""),
        config_element=record.get("config_element", ""),
        processor=record.get("processor", ""),
        binding_style=record.get("apikit_pattern", ""),
        confidence=float(record.get("confidence", 0.85)),
        automation_level=AutomationLevel.PARTIAL if status else AutomationLevel.PARTIAL,
        metadata=record,
    )


def dfdl_mrm_knowledge_from_yaml(format_type: str, record: dict[str, Any]) -> DfdlMrmKnowledgeEntry:
    return DfdlMrmKnowledgeEntry(
        artifact_id=format_type,
        display_name=format_type,
        description=record.get("description", ""),
        format_type=format_type,
        migration_status=record.get("migration_status", "manual_review"),
        mule_equivalent=record.get("mule_equivalent", ""),
        recommendation=record.get("recommendation", "").strip(),
        supported_features=list(record.get("supported_features") or []),
        unsupported_features=list(record.get("unsupported_features") or []),
        confidence=float(record.get("confidence", 0.4)),
        automation_level=AutomationLevel.PARTIAL,
        metadata=record,
    )
