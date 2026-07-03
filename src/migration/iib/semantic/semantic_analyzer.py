"""ESQL semantic analysis pipeline."""
from __future__ import annotations

import re

from migration.iib.ir.iib_ir_models import ESQLStatement
from migration.iib.parsers.esql_parser import ESQLASTParser
from migration.iib.semantic.esql_semantic_models import (
    ESQLSemanticAnalysis,
    StatementSemantics,
    Symbol,
    SymbolKind,
)
from migration.iib.semantic.tree_refs import (
    detect_side_effects,
    extract_identifiers,
    extract_tree_refs,
)

BRANCH_OPENERS = {"IF", "CASE", "WHILE", "FOR", "LOOP", "REPEAT", "DECLARE_HANDLER"}
SCOPE_CLOSERS = {"END IF", "END CASE", "END WHILE", "END LOOP", "END REPEAT", "END FOR", "END HANDLER"}
TERMINAL_KINDS = {"RETURN", "THROW", "PROPAGATE", "SIGNAL", "RESIGNAL"}
RAW_KIND_INFERENCE = (
    ("CREATE LASTCHILD OF", "CREATE_LASTCHILD"),
    ("CREATE FIRSTCHILD OF", "CREATE_FIRSTCHILD"),
    ("CREATE NEXTSIBLING OF", "CREATE_NEXTSIBLING"),
    ("CREATE PREVIOUSSIBLING OF", "CREATE_PREVIOUSSIBLING"),
    ("CREATE PROCEDURE", "CREATE_PROCEDURE"),
    ("CREATE FUNCTION", "CREATE_FUNCTION"),
    ("DECLARE HANDLER", "DECLARE_HANDLER"),
    ("DELETE FIELD", "DELETE_FIELD"),
    ("CREATE FIELD", "CREATE_FIELD"),
    ("BROKER SCHEMA", "BROKER_SCHEMA"),
    ("DECLARE ", "DECLARE"),
    ("RESIGNAL", "RESIGNAL"),
    ("SIGNAL", "SIGNAL"),
    ("PROPAGATE", "PROPAGATE"),
    ("ITERATE", "ITERATE"),
    ("LEAVE", "LEAVE"),
    ("MOVE ", "MOVE"),
    ("SET ", "SET"),
    ("RETURN", "RETURN"),
    ("THROW", "THROW"),
    ("CALL ", "CALL"),
    ("IF ", "IF"),
    ("ELSEIF ", "ELSEIF"),
    ("ELSE", "ELSE"),
    ("WHILE ", "WHILE"),
    ("FOR ", "FOR"),
    ("LOOP", "LOOP"),
    ("REPEAT", "REPEAT"),
    ("CASE ", "CASE"),
    ("WHEN ", "WHEN"),
    ("PASSTHRU", "PASSTHRU"),
    ("SELECT", "SELECT"),
    ("INSERT", "INSERT"),
    ("UPDATE", "UPDATE"),
    ("DELETE", "DELETE"),
)

KEYWORDS = {
    "INPUTROOT", "OUTPUTROOT", "ENVIRONMENT", "TRUE", "FALSE", "NULL", "THEN", "ELSE",
    "END", "IF", "SET", "DECLARE", "RETURN", "CALL", "PASSTHRU", "THROW", "PROPAGATE",
    "CASE", "WHEN", "WHILE", "FOR", "LOOP", "REPEAT", "LEAVE", "ITERATE", "NOT", "AND",
    "OR", "IS", "AS", "CHARACTER", "INTEGER", "BOOLEAN", "DECIMAL", "FLOAT", "DATE",
    "TIME", "TIMESTAMP", "BLOB", "BIT", "CREATE", "DELETE", "FIELD", "TO", "FROM",
    "MODULE", "PROCEDURE", "FUNCTION", "BEGIN", "USER", "EXCEPTION", "VALUES", "DO",
    "TERMINAL", "NONE", "SHARED", "LOCALENVIRONMENT", "INPUTLOCALENVIRONMENT",
    "LASTCHILD", "FIRSTCHILD", "NEXTSIBLING", "PREVIOUSSIBLING", "REFERENCE", "ROW",
    "HANDLER", "PARSE", "XMLNSC", "JSON", "MRM", "DFDL", "OVERLAY", "XMLPARSE",
    "ASBITSTREAM", "FIELDNAME", "FIELDVALUE", "IDENTITY", "LASTMOVE", "CARDINALITY",
    "EXISTS", "COALESCE", "CAST", "SIGNAL", "RESIGNAL", "LEAVE", "ITERATE", "OF",
    "TYPE", "NAME", "VALUE", "PATH", "ENVIRONMENT", "SCHEMA", "BROKER",
}

MODULE_CALL_PATTERN = re.compile(r"\b([A-Z][A-Za-z0-9_]*)\s*\.\s*([A-Za-z_][\w]*)\s*\(")


def effective_kind(statement: ESQLStatement) -> str:
    kind = (statement.kind or statement.statement_type or "UNKNOWN").upper()
    text = re.sub(r"^BEGIN\s+", "", (statement.text or "").strip(), flags=re.IGNORECASE)
    if kind != "RAW":
        return kind
    upper = text.upper()
    for prefix, inferred in RAW_KIND_INFERENCE:
        if upper.startswith(prefix):
            return inferred
    return kind


def is_skippable_statement(statement: ESQLStatement) -> bool:
    text = re.sub(r"^BEGIN\s+", "", (statement.text or "").strip(), flags=re.IGNORECASE).upper()
    if text in {"END", "END;", "BEGIN"}:
        return True
    kind = (statement.kind or statement.statement_type or "").upper()
    return kind == "RAW" and text in {"END", "END;"}


class ESQLSemanticAnalyzer:
    """Analyze parsed ESQL statements into symbols, CFG, DFG, and side effects."""

    def analyze(
        self,
        statements: list[ESQLStatement],
        *,
        module_name: str = "",
        routine_name: str = "",
    ) -> ESQLSemanticAnalysis:
        flat = self._flatten_statements(statements)
        symbols = self._build_symbol_table(flat)
        semantics = [self._analyze_statement(index, stmt, symbols) for index, _, stmt in flat]
        self._build_control_flow(flat, semantics)
        self._build_data_flow(semantics)
        self._mark_dead_code(semantics)
        unresolved = sorted({ref for item in semantics for ref in item.unresolved_references})
        dead = [item.statement_index for item in semantics if item.is_dead_code]
        return ESQLSemanticAnalysis(
            module_name=module_name,
            routine_name=routine_name,
            symbols=symbols,
            statements=semantics,
            unresolved_references=unresolved,
            dead_code_indices=dead,
            metadata={"statement_count": len(flat)},
        )

    def analyze_source(self, esql_body: str, **kwargs: str) -> ESQLSemanticAnalysis:
        """Parse a routine body fragment and analyze it."""
        statements = ESQLASTParser(esql_body.strip()).parse()
        return self.analyze(statements, **kwargs)

    def _flatten_statements(
        self,
        statements: list[ESQLStatement],
        path: str = "",
    ) -> list[tuple[int, str, ESQLStatement]]:
        result: list[tuple[int, str, ESQLStatement]] = []

        def walk(stmts: list[ESQLStatement], prefix: str = "") -> None:
            for position, statement in enumerate(stmts):
                if is_skippable_statement(statement):
                    continue
                stmt_path = f"{prefix}{position}" if prefix else str(position)
                result.append((len(result), stmt_path, statement))
                if statement.children:
                    walk(statement.children, f"{stmt_path}.")

        walk(statements)
        return result

    def _build_symbol_table(self, flat: list[tuple[int, str, ESQLStatement]]) -> list[Symbol]:
        symbols: list[Symbol] = []
        scope_stack = ["routine"]
        known: set[str] = set()

        for index, _, statement in flat:
            kind = effective_kind(statement)
            scope_id = ".".join(scope_stack)

            if kind in {"CREATE_FUNCTION", "CREATE_PROCEDURE"}:
                name = (statement.target or "routine").rsplit(".", 1)[-1]
                symbols.append(Symbol(name=name, kind=SymbolKind.PROCEDURE, scope_id=scope_id, declared_at=index))
                scope_stack.append(name)
                known.add(name)
                continue

            if kind == "DECLARE":
                name = (statement.target or "").strip()
                if name:
                    symbols.append(
                        Symbol(
                            name=name,
                            kind=SymbolKind.VARIABLE,
                            scope_id=scope_id,
                            declared_at=index,
                            type_hint=(statement.expression or "")[:80],
                        )
                    )
                    known.add(name)

            if kind == "SET" and statement.target:
                target = statement.target.strip()
                if target.upper().startswith("SHARED."):
                    symbols.append(
                        Symbol(name=target, kind=SymbolKind.SHARED, scope_id=scope_id, declared_at=index, is_write=True)
                    )
                elif "." not in target and target.upper() not in {k.upper() for k in known}:
                    symbols.append(Symbol(name=target, kind=SymbolKind.VARIABLE, scope_id=scope_id, declared_at=index))
                    known.add(target)

            if kind in BRANCH_OPENERS:
                scope_stack.append(f"block_{index}")

            if kind in SCOPE_CLOSERS or (statement.text or "").strip().upper() in SCOPE_CLOSERS:
                if len(scope_stack) > 1:
                    scope_stack.pop()

        return symbols

    def _analyze_statement(self, index: int, statement: ESQLStatement, symbols: list[Symbol]) -> StatementSemantics:
        kind = effective_kind(statement)
        text = re.sub(r"^BEGIN\s+", "", (statement.text or "").strip(), flags=re.IGNORECASE)
        expression = statement.expression or ""
        full_text = text if text else expression
        read_source = expression if kind == "SET" and expression else full_text

        tree_reads, tree_writes = extract_tree_refs(full_text)
        if statement.target and kind == "SET":
            _, target_writes = extract_tree_refs(f"SET {statement.target} = {expression}")
            tree_writes = sorted(set(tree_writes + target_writes))

        read_set: list[str] = []
        write_set: list[str] = []
        referenced: list[str] = []
        unresolved: list[str] = []

        symbol_names = {symbol.name for symbol in symbols}
        target_name = (statement.target or "").strip()

        if kind == "SET" and target_name:
            write_set.append(target_name)
        if kind == "DECLARE" and target_name:
            write_set.append(target_name)
        if kind == "MOVE" and target_name:
            write_set.append(target_name)
        if kind in {
            "CREATE_FIELD",
            "CREATE_LASTCHILD",
            "CREATE_FIRSTCHILD",
            "CREATE_NEXTSIBLING",
            "CREATE_PREVIOUSSIBLING",
            "CREATE_PARSE",
            "DELETE_FIELD",
        } and target_name:
            write_set.append(target_name)

        for ident in extract_identifiers(read_source if kind == "SET" else full_text):
            if ident.upper() in KEYWORDS:
                continue
            referenced.append(ident)
            if ident in symbol_names:
                read_set.append(ident)

        for match in MODULE_CALL_PATTERN.finditer(full_text):
            module_name = match.group(1)
            if module_name not in symbol_names and module_name not in {"InputRoot", "OutputRoot", "Environment"}:
                unresolved.append(module_name)

        side_effects = detect_side_effects(full_text, kind)
        if tree_writes and any(ref.split(".")[0] in {"OutputRoot", "InputRoot"} or ref.startswith("OutputRoot") for ref in tree_writes):
            if "output_tree_write" not in side_effects:
                side_effects.append("output_tree_write")
        if any(ref.startswith("Environment") for ref in tree_writes):
            if "environment_write" not in side_effects:
                side_effects.append("environment_write")

        return StatementSemantics(
            statement_index=index,
            statement_kind=kind,
            read_set=sorted(set(read_set)),
            write_set=sorted(set(write_set)),
            tree_reads=tree_reads,
            tree_writes=tree_writes,
            referenced_symbols=sorted(set(referenced)),
            unresolved_references=sorted(set(unresolved)),
            side_effects=sorted(set(side_effects)),
        )

    def _build_control_flow(
        self,
        flat: list[tuple[int, str, ESQLStatement]],
        semantics: list[StatementSemantics],
    ) -> None:
        by_index = {item.statement_index: item for item in semantics}
        for position, (index, _, statement) in enumerate(flat):
            kind = effective_kind(statement)
            item = by_index[index]
            if kind in TERMINAL_KINDS:
                item.control_successors = []
                continue
            if position + 1 < len(flat):
                next_index = flat[position + 1][0]
                item.control_successors.append(next_index)
                by_index[next_index].control_predecessors.append(index)

    def _build_data_flow(self, semantics: list[StatementSemantics]) -> None:
        defined: dict[str, int] = {}
        for item in sorted(semantics, key=lambda entry: entry.statement_index):
            for symbol in item.read_set:
                if symbol in defined:
                    dep = defined[symbol]
                    if dep not in item.data_dependencies:
                        item.data_dependencies.append(dep)
            for tree in item.tree_reads:
                key = f"tree:{tree}"
                if key in defined:
                    dep = defined[key]
                    if dep not in item.data_dependencies:
                        item.data_dependencies.append(dep)
            for symbol in item.write_set:
                defined[symbol] = item.statement_index
            for tree in item.tree_writes:
                defined[f"tree:{tree}"] = item.statement_index

    def _mark_dead_code(self, semantics: list[StatementSemantics]) -> None:
        if not semantics:
            return
        reachable: set[int] = {semantics[0].statement_index}
        queue = [semantics[0].statement_index]
        by_index = {item.statement_index: item for item in semantics}
        while queue:
            current = queue.pop(0)
            item = by_index.get(current)
            if not item:
                continue
            for successor in item.control_successors:
                if successor not in reachable:
                    reachable.add(successor)
                    queue.append(successor)
        for item in semantics:
            if item.statement_index not in reachable:
                item.reachable = False
                item.is_dead_code = True
