"""Validate and enrich message tree references using the knowledge registry."""
from __future__ import annotations

from migration.iib.knowledge.message_tree_registry import MessageTreeRegistry
from migration.iib.knowledge.models.message_tree import TreeOperationKind
from migration.iib.semantic.message_tree_models import EnrichedTreeReference


class MessageTreeValidator:
    """Apply knowledge-driven validation rules to tree references."""

    def __init__(self, registry: MessageTreeRegistry | None = None) -> None:
        self._registry = registry or MessageTreeRegistry()

    def enrich_reference(self, esql_path: str, access: str) -> EnrichedTreeReference:
        parsed = self._registry.parse_path(esql_path)
        entry = self._registry.resolve_path(esql_path)
        issues: list[str] = []

        if entry is None:
            issues.append("unsupported_tree")
            return EnrichedTreeReference(
                esql_path=esql_path,
                tree_name=parsed[0] if parsed else esql_path.split(".")[0],
                domain=parsed[1] if parsed else None,
                field_path=parsed[2] if parsed else None,
                access=access,
                operation_kind=TreeOperationKind.UNKNOWN.value,
                confidence=0.4,
                validation_issues=issues,
            )

        operation_kind = entry.classify_access(access)
        if parsed and parsed[1] and entry.domain is None:
            domain_entry = self._registry.get_tree(parsed[0], parsed[1])
            if domain_entry is None:
                issues.append("unknown_domain")
            else:
                entry = domain_entry
                operation_kind = entry.classify_access(access)

        for rule_id in entry.validation_rules:
            rule = self._registry.get_validation_rule(rule_id)
            if rule:
                issues.append(f"{rule_id}:{rule.get('severity', 'warning')}")

        if access == "write" and entry.tree_name == "InputRoot":
            issues.append("input_root_write_unsafe:warning")
        if access == "write" and entry.tree_name == "Environment" and "Destination" in esql_path:
            issues.append("local_environment_destination:warning")

        return EnrichedTreeReference(
            esql_path=esql_path,
            tree_name=parsed[0] if parsed else entry.tree_name,
            domain=parsed[1] if parsed else entry.domain,
            field_path=parsed[2] if parsed else None,
            access=access,
            operation_kind=operation_kind.value,
            purpose=entry.purpose,
            mule_equivalent=entry.mule_equivalent,
            mule_expression=self._registry.mule_expression(esql_path),
            output_mime_type=entry.output_mime_type,
            payload_effect=entry.has_payload_effect(access),
            transport_effect=entry.has_transport_effect(access),
            scope=entry.scope.value,
            lifetime=entry.lifetime,
            confidence=entry.confidence,
            validation_issues=issues,
            knowledge_ref=entry.lookup_key,
        )

    def validate_paths(self, reads: list[str], writes: list[str]) -> list[str]:
        issues: list[str] = []
        for path in reads:
            ref = self.enrich_reference(path, "read")
            issues.extend(ref.validation_issues)
        for path in writes:
            ref = self.enrich_reference(path, "write")
            issues.extend(ref.validation_issues)
        if writes and not reads:
            issues.append("potential_payload_loss:warning")
        return sorted(set(issues))
