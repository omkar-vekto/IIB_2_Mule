"""Resolve IIB Compute computeExpression references to parsed ESQL routine bodies."""
from __future__ import annotations

import re
from dataclasses import dataclass

from migration.iib.ir.iib_ir_models import ESQLModule, ESQLStatement, MigrationProject, Node, Transformation


def normalize_esql_name(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"[^A-Za-z0-9_]", "", str(value)).lower()


@dataclass
class ResolvedESQL:
    module: ESQLModule
    transformation: Transformation
    routine: str
    statements: list[ESQLStatement]


class ESQLResolver:
    def __init__(self, project: MigrationProject) -> None:
        self._project = project
        self._modules_by_name: dict[str, tuple[ESQLModule, Transformation]] = {}
        self._modules_by_file_stem: dict[str, tuple[ESQLModule, Transformation]] = {}
        self._routines_by_name: dict[str, list[tuple[ESQLModule, Transformation]]] = {}
        self._index_transformations()

    def _index_transformations(self) -> None:
        for transformation in self._project.transformations:
            source_stem = ""
            if transformation.source_file:
                source_stem = normalize_esql_name(path_stem(transformation.source_file))
            for module in transformation.esql_modules:
                module_key = normalize_esql_name(module.name)
                if module_key:
                    self._modules_by_name[module_key] = (module, transformation)
                if source_stem:
                    self._modules_by_file_stem[source_stem] = (module, transformation)
                for statement in module.statements:
                    if statement.kind in {"CREATE_FUNCTION", "CREATE_PROCEDURE"} and statement.target:
                        routine_key = normalize_esql_name(statement.target.rsplit(".", 1)[-1])
                        self._routines_by_name.setdefault(routine_key, []).append((module, transformation))

    def resolve_compute(self, node: Node) -> ResolvedESQL | None:
        configuration = node.configuration or {}
        module_name, routine_name = parse_compute_expression(configuration.get("computeExpression", ""))
        routine_name = routine_name or "Main"

        candidates: list[tuple[ESQLModule, Transformation]] = []
        if module_name:
            module_key = normalize_esql_name(module_name)
            if module_key in self._modules_by_name:
                candidates.append(self._modules_by_name[module_key])
            else:
                for key, value in self._modules_by_name.items():
                    if module_key in key or key in module_key:
                        candidates.append(value)

        if not candidates:
            node_key = normalize_esql_name(node.name)
            if node_key in self._modules_by_file_stem:
                candidates.append(self._modules_by_file_stem[node_key])
            if node_key in self._modules_by_name:
                candidates.append(self._modules_by_name[node_key])

        if not candidates and routine_name:
            candidates.extend(self._routines_by_name.get(normalize_esql_name(routine_name), []))

        if not candidates and self._project.transformations:
            for transformation in self._project.transformations:
                for module in transformation.esql_modules:
                    candidates.append((module, transformation))

        seen: set[str] = set()
        for module, transformation in candidates:
            identity = f"{module.name}|{transformation.source_file}"
            if identity in seen:
                continue
            seen.add(identity)
            statements = routine_body_statements(module, routine_name)
            if statements:
                return ResolvedESQL(
                    module=module,
                    transformation=transformation,
                    routine=routine_name,
                    statements=statements,
                )
        return None


def path_stem(path: str) -> str:
    from pathlib import Path

    return Path(path).stem


def parse_compute_expression(expression: str) -> tuple[str | None, str | None]:
    if not expression:
        return None, None
    text = str(expression).strip()
    routine_match = re.search(r"(?:esql:routine:|routine[/:#]+)([^#]+)", text, re.IGNORECASE)
    if routine_match:
        ref = routine_match.group(1).strip().strip("/")
        if "." in ref:
            module, routine = ref.rsplit(".", 1)
            return module.strip(), routine.strip()
        return ref, "Main"
    hash_match = re.search(r"#([^#]+)\.([A-Za-z_][\w]*)", text)
    if hash_match:
        return hash_match.group(1), hash_match.group(2)
    return None, None


def routine_body_statements(module: ESQLModule, routine: str) -> list[ESQLStatement]:
    routine_key = normalize_esql_name(routine)
    for statement in module.statements:
        if statement.kind not in {"CREATE_FUNCTION", "CREATE_PROCEDURE"}:
            continue
        target = statement.target or ""
        target_key = normalize_esql_name(target.rsplit(".", 1)[-1])
        if routine_key and target_key and target_key != routine_key:
            continue
        body = _flatten_executable_statements(statement.children)
        if body:
            return body
    return _flatten_executable_statements(
        [statement for statement in module.statements if statement.kind not in {"CREATE_FUNCTION", "CREATE_PROCEDURE", "CREATE_MODULE"}]
    )


def _flatten_executable_statements(statements: list[ESQLStatement]) -> list[ESQLStatement]:
    from migration.iib.semantic.semantic_analyzer import effective_kind, is_skippable_statement

    flat: list[ESQLStatement] = []
    for statement in statements:
        if is_skippable_statement(statement):
            continue
        kind = effective_kind(statement)
        if kind in {"CREATE_FUNCTION", "CREATE_PROCEDURE"}:
            flat.extend(_flatten_executable_statements(statement.children))
            continue
        if kind == "RAW":
            upper = (statement.text or "").upper()
            if upper.startswith(("CREATE COMPUTE MODULE", "END MODULE")):
                continue
            if statement.children:
                flat.extend(_flatten_executable_statements(statement.children))
                continue
        flat.append(statement)
    return flat


def link_compute_nodes(project: MigrationProject) -> None:
    from migration.iib.generators.compute_classifier import attach_compute_graph
    from migration.iib.ir.iib_ir_models import NodeKind

    resolver = ESQLResolver(project)
    for flow in [*project.flows, *project.subflows]:
        for node in flow.nodes:
            if node.kind != NodeKind.COMPUTE:
                continue
            resolved = resolver.resolve_compute(node)
            configuration = dict(node.configuration or {})
            if resolved:
                configuration["esqlModule"] = resolved.module.name
                configuration["esqlRoutine"] = resolved.routine
                configuration["esqlSourceFile"] = resolved.transformation.source_file
                configuration["esqlStatementCount"] = len(resolved.statements)
            node.configuration = configuration
            attach_compute_graph(node, project)
