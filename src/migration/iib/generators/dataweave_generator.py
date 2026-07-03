"""DataWeave 2.0 generator – uses knowledge base for ESQL→DW mappings."""
from __future__ import annotations

import re
import textwrap
from typing import Optional

from migration.iib.ir.iib_ir_models import ESQLStatement, MigrationProject, Transformation
from migration.iib.knowledge.loader import KnowledgeLoader


class DataWeaveGenerator:
    """Generates DataWeave 2.0 scripts from ESQL AST and graphical mapping IR."""

    def __init__(self) -> None:
        self._kb = KnowledgeLoader()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def generate(self, project: MigrationProject) -> str:
        """Generate a single combined DWL file for the whole project (used for preview)."""
        output_type = "application/xml" if self._needs_xml(project) else "application/json"
        sections: list[str] = [
            "%dw 2.0",
            "import * from dw::core::Strings",
            f'output {output_type} skipNullOn="everywhere"',
        ]
        sections.extend(self._variables(project))
        sections.append("---")
        if not project.transformations:
            sections.append("payload")
            return "\n".join(sections) + "\n"

        fields: list[str] = []
        for transformation in project.transformations:
            fields.extend(self._fields_for_transformation(transformation))
        body = "{\n" + ",\n".join(f"  {f}" for f in (fields or ["payload: payload"])) + "\n}"
        sections.append(body)
        return "\n".join(sections) + "\n"

    def generate_for_transformation(self, transformation: Transformation, output_type: str = "application/json") -> str:
        """Generate a DWL file for a single Transformation (one ESQL module)."""
        lines: list[str] = [
            "%dw 2.0",
            "import * from dw::core::Strings",
            f'output {output_type} skipNullOn="everywhere"',
            "---",
        ]
        esql_stmts = []
        for em in transformation.esql_modules:
            esql_stmts.extend(em.statements if hasattr(em, "statements") else [])

        fields = self._esql_stmts_to_dw_fields(esql_stmts)
        if not fields and (transformation.source_fields or transformation.target_fields):
            fields = list(self._fields_for_transformation(transformation))

        if not fields:
            lines.append("payload")
        else:
            lines.append("{\n" + ",\n".join(f"  {f}" for f in fields) + "\n}")
        return "\n".join(lines) + "\n"

    def generate_mapping_from_statements(
        self,
        statements: list[ESQLStatement],
        output_type: str = "application/json",
    ) -> str:
        """Generate DWL from mapping-only ESQL statements (OutputRoot assignments and value IFs)."""
        lines: list[str] = [
            "%dw 2.0",
            "import * from dw::core::Strings",
            f'output {output_type} skipNullOn="everywhere"',
            "---",
        ]
        fields: list[str] = []
        entries: list[tuple[list[str], str]] = []
        inline_fields: list[str] = []
        for statement in statements:
            entry = self._mapping_entry(statement)
            if entry:
                entries.append(entry)
                continue
            converted = self._stmt_to_dw_field(statement)
            if converted and not converted.strip().startswith("//"):
                inline_fields.append(converted)
        if entries:
            fields.append(self._entries_to_nested_object(entries))
        fields.extend(inline_fields)
        if not fields:
            lines.append("payload")
        else:
            if len(fields) == 1 and fields[0].startswith("{"):
                lines.append(fields[0])
            else:
                lines.append("{\n" + ",\n".join(f"  {f}" for f in fields) + "\n}")
        return "\n".join(lines) + "\n"

    def infer_output_type(self, statements: list[ESQLStatement]) -> str:
        for statement in statements:
            target = (statement.target or "") + " " + (statement.text or "")
            if "XMLNSC" in target.upper() or "XMLNS" in target.upper():
                return "application/xml"
            for child in statement.children or []:
                if self.infer_output_type([child]) == "application/xml":
                    return "application/xml"
        return "application/json"

    def payload_expression(self, expr: str) -> str:
        expr = expr.strip()
        upper = expr.upper()
        if upper.startswith("ENVIRONMENT.VARIABLES."):
            return f"vars.{expr.split('.')[-1]}"
        if upper.startswith("ENVIRONMENT."):
            return self._kb.resolve_env_ref(expr)
        for prefix in ("InputRoot.JSON.Data.", "InputRoot.XMLNSC.", "InputRoot.XMLNS.", "InputRoot."):
            if upper.startswith(prefix):
                return f"payload.{expr[len(prefix):]}"
        if re.fullmatch(r"[A-Za-z_][\w]*", expr):
            return f"vars.{expr}"
        return self._expression_to_dw(expr)

    def generate_map_transform(self, map_data: dict) -> str:
        """Generate DWL from a graphical mapping IR (Phase 7: Map Conversion)."""
        output_type = "application/json"
        lines = [
            "%dw 2.0",
            f'output {output_type} skipNullOn="everywhere"',
            "---",
        ]
        fields: list[str] = []
        for move in map_data.get("moves", []):
            target = self._field_name(move.get("target", ""))
            source = self._resolve_map_source(move)
            if target and source:
                fields.append(f"{target}: {source}")
        for assign in map_data.get("assigns", []):
            target = self._field_name(assign.get("target", ""))
            value = self._quote(assign.get("value", "null"))
            if target:
                fields.append(f"{target}: {value}")
        for concat in map_data.get("concats", []):
            target = self._field_name(concat.get("target", ""))
            parts = " ++ ".join(f"payload.{self._field_name(p)}" for p in concat.get("sources", []))
            if target and parts:
                fields.append(f"{target}: {parts}")
        for cond in map_data.get("conditionals", []):
            target = self._field_name(cond.get("target", ""))
            condition = self._map_condition(cond)
            true_val = self._resolve_map_source(cond.get("true_value", {}))
            false_val = self._resolve_map_source(cond.get("false_value", {}))
            if target:
                fields.append(f"{target}: if ({condition}) {true_val} else {false_val}")
        for foreach in map_data.get("for_each", []):
            target = self._field_name(foreach.get("target", "items"))
            source = self._field_name(foreach.get("source", "items"))
            inner = self._build_foreach_body(foreach.get("body", []))
            fields.append(f"{target}: payload.{source} map (item) -> {inner}")

        if not fields:
            lines.append("payload")
        else:
            lines.append("{\n" + ",\n".join(f"  {f}" for f in fields) + "\n}")
        return "\n".join(lines) + "\n"

    # ------------------------------------------------------------------
    # Core conversion helpers
    # ------------------------------------------------------------------
    def _fields_for_transformation(self, transformation: Transformation) -> list[str]:
        fields: list[str] = []
        for source, target in zip(transformation.source_fields, transformation.target_fields, strict=False):
            fields.append(f"{self._field_name(target)}: payload.{self._field_name(source)}")
        for stmt in self._collect_esql_statements(transformation):
            converted = self._stmt_to_dw_field(stmt)
            if converted:
                fields.append(converted)
        return fields

    def _esql_stmts_to_dw_fields(self, stmts: list) -> list[str]:
        return [f for stmt in stmts for f in [self._stmt_to_dw_field(stmt)] if f]

    def _stmt_to_dw_field(self, stmt: ESQLStatement) -> Optional[str]:
        kind = (stmt.kind or "").upper()
        if kind == "SET":
            return self._set_to_dw(stmt)
        if kind == "MOVE":
            return self._move_to_dw(stmt)
        if kind == "IF":
            return self._if_to_dw(stmt)
        if kind == "CASE":
            return self._case_to_dw(stmt)
        if kind in ("WHILE", "LOOP", "FOR", "REPEAT"):
            return self._loop_to_dw(stmt)
        if kind == "CREATE_FIELD":
            return self._create_field_to_dw(stmt)
        if kind in (
            "CREATE_LASTCHILD",
            "CREATE_FIRSTCHILD",
            "CREATE_NEXTSIBLING",
            "CREATE_PREVIOUSSIBLING",
        ):
            return self._create_tree_element_to_dw(stmt, kind)
        if kind == "CREATE_PARSE":
            return self._create_parse_to_dw(stmt)
        if kind == "DELETE_FIELD":
            return self._delete_field_to_dw(stmt)
        if kind == "RETURN":
            return f"payload: {self._expression_to_dw(stmt.expression)}"
        if kind == "DB_SELECT":
            return self._db_select_to_dw(stmt)
        if kind == "PROPAGATE":
            return None  # routing; handled by Mule flow-ref
        if kind == "THROW":
            return self._throw_to_dw_comment(stmt)
        if kind in ("LEAVE", "ITERATE"):
            return f"// {kind} {stmt.expression or ''} — loop control preserved in flow structure"
        return None

    # ------------------------------------------------------------------
    # SET statement
    # ------------------------------------------------------------------
    def _set_to_dw(self, stmt: ESQLStatement) -> Optional[str]:
        target_raw = (stmt.target or "").strip()
        if not target_raw or not stmt.expression:
            return None
        dw_key = self._iib_path_to_dw_key(target_raw)
        dw_val = self._expression_to_dw(stmt.expression)
        null_guard = dw_val if dw_val == "null" else f"{dw_val} default null"
        return f"{dw_key}: {null_guard}"

    def _mapping_entry(self, stmt: ESQLStatement) -> Optional[tuple[list[str], str]]:
        kind = (stmt.kind or stmt.statement_type or "").upper()
        if kind == "SET":
            target_raw = (stmt.target or "").strip()
            if not target_raw.upper().startswith("OUTPUTROOT.") or not stmt.expression:
                return None
            parts = self._output_root_parts(target_raw)
            if not parts:
                return None
            value = self._expression_to_dw(stmt.expression)
            return parts, value
        if kind == "MOVE":
            target_raw = (stmt.target or "").strip()
            if not target_raw.upper().startswith("OUTPUTROOT."):
                return None
            parts = self._output_root_parts(target_raw)
            source = (stmt.expression or "").strip()
            value = self._expression_to_dw(source) if source else "null"
            return parts, value
        return None

    def _output_root_parts(self, path: str) -> list[str]:
        for prefix in ["OutputRoot.JSON.Data.", "OutputRoot.XMLNSC.", "OutputRoot.XMLNS.", "OutputRoot."]:
            if path.startswith(prefix):
                return [self._field_name(part) for part in path[len(prefix):].split(".") if part]
        return [self._field_name(path.split(".")[-1])]

    def _entries_to_nested_object(self, entries: list[tuple[list[str], str]]) -> str:
        tree: dict[str, object] = {}
        for parts, value in entries:
            cursor: dict[str, object] = tree
            for part in parts[:-1]:
                next_cursor = cursor.get(part)
                if not isinstance(next_cursor, dict):
                    next_cursor = {}
                    cursor[part] = next_cursor
                cursor = next_cursor
            cursor[parts[-1]] = value

        def render(node: dict[str, object], indent: int = 0) -> str:
            pad = "  " * indent
            lines: list[str] = []
            for key, item in node.items():
                if isinstance(item, dict):
                    lines.append(f"{pad}{key}: {{\n{render(item, indent + 1)}\n{pad}}}")
                else:
                    lines.append(f"{pad}{key}: {item}")
            return ",\n".join(lines)

        return "{\n" + render(tree, 1) + "\n}"

    def _iib_path_to_dw_key(self, path: str) -> str:
        """Convert 'OutputRoot.JSON.Data.orderId' → 'orderId'."""
        skip_prefixes = ["OutputRoot.JSON.Data.", "OutputRoot.XMLNSC.", "OutputRoot.XMLNS.", "OutputRoot."]
        for prefix in skip_prefixes:
            if path.startswith(prefix):
                remainder = path[len(prefix):]
                parts = remainder.split(".")
                return self._field_name(parts[-1])
        parts = path.split(".")
        return self._field_name(parts[-1])

    # ------------------------------------------------------------------
    # IF statement
    # ------------------------------------------------------------------
    def _if_to_dw(self, stmt: ESQLStatement) -> Optional[str]:
        condition = self._expression_to_dw(stmt.condition or "true")
        true_fields: list[str] = []
        false_fields: list[str] = []
        for child in stmt.children or []:
            if child.kind == "ELSE":
                for sub in child.children or []:
                    f = self._stmt_to_dw_field(sub)
                    if f:
                        false_fields.append(f)
            else:
                f = self._stmt_to_dw_field(child)
                if f:
                    true_fields.append(f)
        if true_fields:
            true_part = "{\n" + ",\n".join(f"    {f}" for f in true_fields) + "\n  }"
            false_part = ("{\n" + ",\n".join(f"    {f}" for f in false_fields) + "\n  }") if false_fields else "null"
            return f"(if ({condition}) {true_part} else {false_part})"
        return None

    # ------------------------------------------------------------------
    # CASE statement
    # ------------------------------------------------------------------
    def _case_to_dw(self, stmt: ESQLStatement) -> Optional[str]:
        subj = self._expression_to_dw(stmt.expression or "payload")
        cases: list[str] = []
        default_val = "null"
        for child in stmt.children or []:
            if child.kind == "WHEN":
                when_val = self._expression_to_dw(child.condition or "null")
                result = self._expression_to_dw(child.expression or "null")
                cases.append(f"    case ({subj} == {when_val}) -> {result}")
            elif child.kind == "ELSE":
                default_val = self._expression_to_dw(child.expression or "null")
        if cases:
            body = "\n".join(cases) + f"\n    else -> {default_val}"
            return f"({subj} match {{\n{body}\n  }})"
        return None

    # ------------------------------------------------------------------
    # LOOP statements
    # ------------------------------------------------------------------
    def _loop_to_dw(self, stmt: ESQLStatement) -> Optional[str]:
        source = self._expression_to_dw(stmt.expression or "payload")
        inner_fields = [f for child in (stmt.children or []) for f in [self._stmt_to_dw_field(child)] if f]
        if inner_fields:
            inner = "{\n" + ",\n".join(f"      {f}" for f in inner_fields) + "\n    }"
            return f"items: {source} map (item, index) -> {inner}"
        return None

    # ------------------------------------------------------------------
    # CREATE FIELD
    # ------------------------------------------------------------------
    def _create_field_to_dw(self, stmt: ESQLStatement) -> Optional[str]:
        target = self._tree_path_to_dw_key(stmt.target or "field")
        value = self._expression_to_dw(stmt.expression) if stmt.expression else "null"
        return f"{target}: {value}"

    def _create_tree_element_to_dw(self, stmt: ESQLStatement, kind: str) -> Optional[str]:
        target = self._tree_path_to_dw_key(stmt.target or "field")
        value = self._expression_to_dw(stmt.expression) if stmt.expression else "{}"
        op = kind.replace("CREATE_", "").replace("_", " ").title()
        if value in {"{}", "null"}:
            return f"{target}: {{}} // {op}"
        return f"{target}: {value} // {op}"

    def _create_parse_to_dw(self, stmt: ESQLStatement) -> Optional[str]:
        target = self._tree_path_to_dw_key(stmt.target or "field")
        source = self._expression_to_dw(stmt.expression or "payload")
        parse_type = (stmt.condition or "XMLNSC").upper()
        if parse_type == "JSON":
            return f"{target}: read({source}, 'application/json')"
        if parse_type == "XMLNSC":
            return f"{target}: read({source}, 'application/xml')"
        return f"{target}: {source} // PARSE as {parse_type}"

    def _delete_field_to_dw(self, stmt: ESQLStatement) -> Optional[str]:
        target = self._tree_path_to_dw_key(stmt.target or "field")
        return f"// DELETE FIELD {target} — omit key or set null in output object"

    def _move_to_dw(self, stmt: ESQLStatement) -> Optional[str]:
        target_raw = (stmt.target or "").strip()
        if not target_raw:
            return None
        dw_key = self._tree_path_to_dw_key(target_raw)
        source = (stmt.expression or "").strip()
        value = self._expression_to_dw(source) if source else "null"
        return f"{dw_key}: {value}"

    def _tree_path_to_dw_key(self, path: str) -> str:
        if path.upper().startswith("OUTPUTROOT."):
            return self._iib_path_to_dw_key(path)
        return self._field_name(path.split(".")[-1])

    # ------------------------------------------------------------------
    # DB SELECT
    # ------------------------------------------------------------------
    def _db_select_to_dw(self, stmt: ESQLStatement) -> Optional[str]:
        return (
            "// DB operation migrated to db:select connector\n"
            f"// Original: {(stmt.expression or '').strip()[:80]}"
        )

    # ------------------------------------------------------------------
    # THROW
    # ------------------------------------------------------------------
    def _throw_to_dw_comment(self, stmt: ESQLStatement) -> Optional[str]:
        return f"// THROW '{stmt.expression}' → <raise-error type=\"APP:ERROR\"/>"

    # ------------------------------------------------------------------
    # Expression conversion
    # ------------------------------------------------------------------
    def _expression_to_dw(self, expr: str) -> str:
        if not expr:
            return "null"
        expr = expr.strip()

        # Null keyword
        if expr.upper() == "NULL":
            return "null"
        if expr.upper() == "TRUE":
            return "true"
        if expr.upper() == "FALSE":
            return "false"

        # Standalone keywords (no parentheses)
        kw_map = {
            "CURRENT_DATE": "now() as Date",
            "CURRENT_TIME": "now() as Time",
            "CURRENT_TIMESTAMP": "now()",
        }
        if expr.upper() in kw_map:
            return kw_map[expr.upper()]

        # String concatenation || must be converted BEFORE path resolution
        # to handle compound expressions like "A || ' ' || B"
        if "||" in expr:
            parts = [self._expression_to_dw(p.strip()) for p in expr.split("||")]
            return " ++ ".join(parts)

        # Use knowledge base for environment references (only for pure paths)
        upper_expr = expr.upper()
        if upper_expr.startswith("ENVIRONMENT.VARIABLES."):
            return f"vars.{expr.split('.')[-1]}"
        for iib_path in [
            "InputRoot.", "OutputRoot.", "InputLocalEnvironment",
            "Environment.", "LocalEnvironment",
        ]:
            if expr.startswith(iib_path) and "||" not in expr:
                return self._kb.resolve_env_ref(expr)

        # String concatenation operator
        expr = expr.replace("||", "++")

        # OVERLAY
        overlay_m = re.match(
            r"OVERLAY\s*\(\s*(.+?)\s+PLACING\s+(.+?)\s+FROM\s+(\d+)(?:\s+FOR\s+(\d+))?\s*\)",
            expr,
            re.IGNORECASE | re.DOTALL,
        )
        if overlay_m:
            base = self._expression_to_dw(overlay_m.group(1))
            placement = self._expression_to_dw(overlay_m.group(2))
            start = int(overlay_m.group(3))
            length = int(overlay_m.group(4)) if overlay_m.group(4) else 0
            if length:
                end = start + length - 1
                return f"({base}[0 to {start - 2}]) ++ {placement} ++ ({base}[{end} to -1])"
            return f"({base}[0 to {start - 2}]) ++ {placement} ++ ({base}[{start - 1} to -1])"

        # XMLPARSE
        xmlparse_m = re.match(r"XMLPARSE\s*\(\s*(.+?)\s*\)", expr, re.IGNORECASE | re.DOTALL)
        if xmlparse_m:
            return f"read({self._expression_to_dw(xmlparse_m.group(1))}, 'application/xml')"

        # ASBITSTREAM
        asbit_m = re.match(r"ASBITSTREAM\s*\(\s*(.+?)\s*\)", expr, re.IGNORECASE | re.DOTALL)
        if asbit_m:
            return f"write({self._expression_to_dw(asbit_m.group(1))}, 'application/octet-stream')"

        # FIELDNAME / FIELDVALUE / IDENTITY
        fieldname_m = re.match(r"FIELDNAME\s*\(\s*(.+?)\s*\)", expr, re.IGNORECASE)
        if fieldname_m:
            return f"keysOf({self._expression_to_dw(fieldname_m.group(1))})[0]"
        fieldvalue_m = re.match(r"FIELDVALUE\s*\(\s*(.+?)\s*\)", expr, re.IGNORECASE)
        if fieldvalue_m:
            inner = self._expression_to_dw(fieldvalue_m.group(1))
            return f"({inner}).{inner.split('.')[-1]}" if "." in inner else inner
        identity_m = re.match(r"IDENTITY\s*\(\s*(.+?)\s*\)", expr, re.IGNORECASE)
        if identity_m:
            return self._expression_to_dw(identity_m.group(1))

        # Function calls – look up from knowledge base first
        func_match = re.match(r"^([A-Z_]+)\s*\((.+)\)\s*$", expr, re.DOTALL)
        if func_match:
            func_name = func_match.group(1)
            args_raw = func_match.group(2)
            dw_func = self._kb.esql_to_dw(func_name)
            if dw_func:
                return self._convert_known_func(func_name, dw_func, args_raw)

        # CAST handling
        cast_m = re.match(r"CAST\((.+?)\s+AS\s+(\w+)(?:\s+FORMAT\s+'([^']+)')?\)", expr, re.IGNORECASE)
        if cast_m:
            src = self._expression_to_dw(cast_m.group(1))
            type_name = cast_m.group(2).upper()
            fmt = cast_m.group(3)
            dw_type = {"CHARACTER": "String", "INTEGER": "Number", "FLOAT": "Number",
                       "DATE": "Date", "TIMESTAMP": "DateTime", "BLOB": "Binary"}.get(type_name, type_name)
            if fmt:
                return f"{src} as {dw_type} {{format: '{fmt}'}}"
            return f"{src} as {dw_type}"

        # EXTRACT
        extract_m = re.match(r"EXTRACT\s*\(\s*(\w+)\s+FROM\s+(.+)\)", expr, re.IGNORECASE)
        if extract_m:
            field = extract_m.group(1).lower()
            src = self._expression_to_dw(extract_m.group(2))
            field_map = {"year": "year", "month": "month", "day": "day", "hour": "hour",
                         "minute": "minutes", "second": "seconds"}
            dw_field = field_map.get(field, field)
            return f"({src}).{dw_field}"

        # COALESCE shorthand
        coalesce_m = re.match(r"COALESCE\s*\((.+)\)", expr, re.IGNORECASE | re.DOTALL)
        if coalesce_m:
            parts = [self._expression_to_dw(p.strip()) for p in coalesce_m.group(1).split(",")]
            return " default ".join(parts)

        # Comparison operators
        expr = re.sub(r"\bAND\b", "and", expr, flags=re.IGNORECASE)
        expr = re.sub(r"\bOR\b", "or", expr, flags=re.IGNORECASE)
        expr = re.sub(r"\bNOT\b", "not", expr, flags=re.IGNORECASE)
        expr = re.sub(r"\bIS NULL\b", "== null", expr, flags=re.IGNORECASE)
        expr = re.sub(r"\bIS NOT NULL\b", "!= null", expr, flags=re.IGNORECASE)
        expr = re.sub(r"\bLIKE\b", "matches", expr, flags=re.IGNORECASE)

        # Quoted string → keep as-is
        if expr.startswith("'") and expr.endswith("'"):
            return f'"{expr[1:-1]}"'

        if re.fullmatch(r"[A-Za-z_][\w]*", expr):
            return f"vars.{expr}"

        return expr

    def _convert_known_func(self, func_name: str, dw_func: str, args_raw: str) -> str:
        args = [a.strip() for a in self._split_args(args_raw)]
        dw_args = [self._expression_to_dw(a) for a in args]
        fn = func_name.upper()
        if fn == "TRIM":
            return f"trim({dw_args[0]})" if dw_args else "trim(payload)"
        if fn == "LTRIM":
            return f"ltrim({dw_args[0]})" if dw_args else "ltrim(payload)"
        if fn == "RTRIM":
            return f"rtrim({dw_args[0]})" if dw_args else "rtrim(payload)"
        if fn in ("UPPER", "LOWER", "ABS", "CEIL", "FLOOR", "ROUND"):
            return f"{dw_func}({dw_args[0]})" if dw_args else f"{dw_func}(payload)"
        if fn in ("SUBSTRING",):
            src = dw_args[0] if dw_args else "payload"
            start = f"({dw_args[1]} - 1)" if len(dw_args) > 1 else "0"
            if len(dw_args) > 2:
                end = f"({dw_args[1]} + {dw_args[2]} - 2)"
                return f"{src}[{start} to {end}]"
            return f"{src}[{start} to -1]"
        if fn == "POSITION":
            return f"indexOf({dw_args[1]}, {dw_args[0]})" if len(dw_args) >= 2 else f"indexOf(payload, {dw_args[0]})"
        if fn in ("LENGTH", "CARDINALITY", "SIZEOFF"):
            return f"sizeOf({dw_args[0]})" if dw_args else "sizeOf(payload)"
        if fn == "REPLACE":
            src = dw_args[0] if dw_args else "payload"
            search = dw_args[1] if len(dw_args) > 1 else '""'
            repl = dw_args[2] if len(dw_args) > 2 else '""'
            return f"replace({src}) with {repl} using {search}"
        if fn == "EXISTS":
            return f"{dw_args[0]} != null" if dw_args else "payload != null"
        if fn == "COALESCE":
            return " default ".join(dw_args)
        if fn in ("CURRENT_DATE",):
            return "now() as Date"
        if fn in ("CURRENT_TIME",):
            return "now() as Time"
        if fn in ("CURRENT_TIMESTAMP",):
            return "now()"
        if fn == "POWER":
            return f"({dw_args[0]} pow {dw_args[1]})" if len(dw_args) >= 2 else "1"
        if fn == "MOD":
            return f"({dw_args[0]} mod {dw_args[1]})" if len(dw_args) >= 2 else "0"
        if fn == "FIELDNAME":
            return f"keysOf({dw_args[0]})[0]" if dw_args else "keysOf(payload)[0]"
        if fn == "FIELDVALUE":
            return dw_args[0] if dw_args else "payload"
        if fn == "IDENTITY":
            return dw_args[0] if dw_args else "payload"
        if fn == "XMLPARSE":
            return f"read({dw_args[0]}, 'application/xml')" if dw_args else "read(payload, 'application/xml')"
        if fn == "ASBITSTREAM":
            return f"write({dw_args[0]}, 'application/octet-stream')" if dw_args else "write(payload, 'application/octet-stream')"
        if fn == "OVERLAY" and len(dw_args) >= 3:
            return f"({dw_args[0]}) overlay {dw_args[1]} at {dw_args[2]}"
        # Generic fallback
        return f"{dw_func}({', '.join(dw_args)})"

    # ------------------------------------------------------------------
    # Variables section (IIB declarations → DW var)
    # ------------------------------------------------------------------
    def _variables(self, project: MigrationProject) -> list[str]:
        lines: list[str] = []
        for transformation in project.transformations:
            for stmt in self._collect_esql_statements(transformation):
                if stmt.kind != "DECLARE":
                    continue

                declared = self._declared_variable_to_dw(stmt)
                if declared:
                    lines.append(declared)
        return lines

    def _declared_variable_to_dw(self, stmt: ESQLStatement) -> str | None:
        if stmt.target:
            initial_value = self._declare_initial_value(stmt.expression or "")
            if initial_value:
                return f"var {self._field_name(stmt.target)} = {self._expression_to_dw(initial_value)}"

        variables = getattr(stmt, "variables", None) or {}
        if isinstance(variables, dict):
            candidates = variables.values()
        else:
            candidates = variables

        for var in candidates:
            if isinstance(var, dict) and var.get("name") and var.get("initial_value"):
                name = self._field_name(var["name"])
                value = self._expression_to_dw(str(var["initial_value"]))
                return f"var {name} = {value}"
            if isinstance(var, str):
                parsed = self._declare_text_to_dw(var)
                if parsed:
                    return parsed
        return None

    def _declare_text_to_dw(self, text: str) -> str | None:
        match = re.match(r"DECLARE\s+([A-Za-z_][\w]*)\s+(.+?);?$", text.strip(), re.IGNORECASE)
        if not match:
            return None
        initial_value = self._declare_initial_value(match.group(2))
        if not initial_value:
            return None
        return f"var {self._field_name(match.group(1))} = {self._expression_to_dw(initial_value)}"

    def _declare_initial_value(self, expression: str) -> str | None:
        expression = expression.strip().rstrip(";")
        if not expression or re.search(r"\bREFERENCE\s+TO\b", expression, re.IGNORECASE):
            return None

        default_match = re.search(r"\bDEFAULT\s+(.+)$", expression, re.IGNORECASE)
        if default_match:
            return default_match.group(1).strip()

        normalized = re.sub(r"^(SHARED|EXTERNAL|CONSTANT)\s+", "", expression, flags=re.IGNORECASE).strip()
        type_match = re.match(
            r"(CHARACTER|CHAR|VARCHAR|INTEGER|INT|BOOLEAN|BOOL|FLOAT|DECIMAL|DATE|TIME|TIMESTAMP)\b(?:\s+(.+))?$",
            normalized,
            re.IGNORECASE,
        )
        if not type_match:
            return None
        value = (type_match.group(2) or "").strip()
        return value or None

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _needs_xml(self, project: MigrationProject) -> bool:
        for t in project.transformations:
            for mod in t.esql_modules:
                code = getattr(mod, "source_code", "") or ""
                if "XMLNSC" in code or "XMLNS" in code or "SOAP" in code.upper():
                    return True
        return any(svc.service_type in ("REST", "SOAP") for svc in project.services)

    def _collect_esql_statements(self, transformation: Transformation) -> list[ESQLStatement]:
        stmts: list[ESQLStatement] = []
        for mod in transformation.esql_modules:
            stmts.extend(getattr(mod, "statements", []) or [])
        return stmts

    @staticmethod
    def _field_name(name: str) -> str:
        clean = re.sub(r"[^a-zA-Z0-9_]", "_", str(name)).strip("_")
        if clean and clean[0].isdigit():
            clean = "_" + clean
        return clean or "field"

    @staticmethod
    def _quote(value: str) -> str:
        if value in ("null", "true", "false"):
            return value
        try:
            float(value)
            return value
        except ValueError:
            pass
        if value.startswith('"') or value.startswith("'"):
            return f'"{value[1:-1]}"'
        return f'"{value}"'

    @staticmethod
    def _split_args(raw: str) -> list[str]:
        """Split function args respecting nested parentheses."""
        args: list[str] = []
        depth = 0
        current: list[str] = []
        for ch in raw:
            if ch == "(" and not (current and current[-1] == "\\"):
                depth += 1
                current.append(ch)
            elif ch == ")" and depth > 0:
                depth -= 1
                current.append(ch)
            elif ch == "," and depth == 0:
                args.append("".join(current).strip())
                current = []
            else:
                current.append(ch)
        if current:
            args.append("".join(current).strip())
        return args

    def _resolve_map_source(self, move: dict) -> str:
        src = move.get("source", "")
        if src:
            return f"payload.{self._field_name(src)}"
        val = move.get("value", "null")
        return self._quote(val)

    def _map_condition(self, cond: dict) -> str:
        field = cond.get("condition_field", "")
        op = cond.get("operator", "==")
        value = self._quote(str(cond.get("condition_value", "null")))
        return f"payload.{self._field_name(field)} {op} {value}"

    def _build_foreach_body(self, body_items: list[dict]) -> str:
        if not body_items:
            return "item"
        fields = [f"{self._field_name(b.get('target',''))}: item.{self._field_name(b.get('source',''))}" for b in body_items if b.get("target")]
        return "{\n    " + ",\n    ".join(fields) + "\n  }" if fields else "item"
