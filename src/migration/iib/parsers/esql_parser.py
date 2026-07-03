from __future__ import annotations

import re
from pathlib import Path

from migration.iib.ir.iib_ir_models import ESQLModule, ESQLStatement, Transformation

# Longest-match-first keyword ordering (critical for CREATE LASTCHILD vs CREATE).
_STATEMENT_KEYWORD_PAIRS: tuple[tuple[str, str], ...] = tuple(
    sorted(
        (
            ("CREATE LASTCHILD OF", "CREATE_LASTCHILD"),
            ("CREATE FIRSTCHILD OF", "CREATE_FIRSTCHILD"),
            ("CREATE NEXTSIBLING OF", "CREATE_NEXTSIBLING"),
            ("CREATE PREVIOUSSIBLING OF", "CREATE_PREVIOUSSIBLING"),
            ("CREATE FUNCTION", "CREATE_FUNCTION"),
            ("CREATE PROCEDURE", "CREATE_PROCEDURE"),
            ("DECLARE HANDLER", "DECLARE_HANDLER"),
            ("DELETE FIELD", "DELETE_FIELD"),
            ("CREATE FIELD", "CREATE_FIELD"),
            ("BROKER SCHEMA", "BROKER_SCHEMA"),
            ("DECLARE", "DECLARE"),
            ("RESIGNAL", "RESIGNAL"),
            ("PROPAGATE", "PROPAGATE"),
            ("PASSTHRU", "PASSTHRU"),
            ("ELSEIF", "ELSEIF"),
            ("SELECT", "SELECT"),
            ("INSERT", "INSERT"),
            ("UPDATE", "UPDATE"),
            ("DELETE", "DELETE"),
            ("RETURN", "RETURN"),
            ("SIGNAL", "SIGNAL"),
            ("ITERATE", "ITERATE"),
            ("THROW", "THROW"),
            ("WHILE", "WHILE"),
            ("REPEAT", "REPEAT"),
            ("LEAVE", "LEAVE"),
            ("CALL", "CALL"),
            ("CASE", "CASE"),
            ("WHEN", "WHEN"),
            ("LOOP", "LOOP"),
            ("MOVE", "MOVE"),
            ("ELSE", "ELSE"),
            ("SET", "SET"),
            ("FOR", "FOR"),
            ("IF", "IF"),
        ),
        key=lambda pair: len(pair[0]),
        reverse=True,
    )
)

_BRANCH_STATEMENT_TYPES = frozenset(
    {"IF", "CASE", "WHILE", "LOOP", "REPEAT", "FOR", "CREATE_FUNCTION", "CREATE_PROCEDURE", "DECLARE_HANDLER"}
)

_END_BLOCK_PREFIXES = (
    "END IF",
    "END CASE",
    "END WHILE",
    "END LOOP",
    "END REPEAT",
    "END FOR",
    "END MODULE",
    "END HANDLER",
)


class ESQLParser:
    module_pattern = re.compile(r"CREATE\s+(?:COMPUTE\s+)?MODULE\s+([A-Za-z_][\w.]*)", re.IGNORECASE)

    def parse(self, path: Path) -> Transformation:
        text = path.read_text(encoding="utf-8", errors="ignore")
        modules = self._parse_modules(text, path)
        return Transformation(
            name=path.stem,
            esql_modules=modules,
            source_file=str(path),
            functions=sorted({fn for module in modules for fn in module.functions}),
        )

    def _parse_modules(self, text: str, path: Path) -> list[ESQLModule]:
        matches = list(self.module_pattern.finditer(text))
        if not matches:
            return [self._module_from_block(path.stem, text, path)]
        modules: list[ESQLModule] = []
        for index, match in enumerate(matches):
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
            modules.append(self._module_from_block(match.group(1), text[match.start() : end], path))
        return modules

    def _module_from_block(self, name: str, block: str, path: Path) -> ESQLModule:
        parser = ESQLASTParser(block)
        statements = parser.parse()
        functions = [
            statement.target or statement.expression or "anonymous"
            for statement in statements
            if statement.statement_type in {"CREATE_FUNCTION", "CREATE_PROCEDURE"}
        ]
        declarations = [statement.text for statement in statements if statement.statement_type == "DECLARE"]
        return ESQLModule(name=name, functions=functions, declarations=declarations, statements=statements, source_file=str(path))

    def _compact(self, value: str) -> str:
        return re.sub(r"\s+", " ", value).strip()


class ESQLTokenizer:
    def __init__(self, text: str) -> None:
        self.text = self._strip_comments(text)

    def statements(self) -> list[str]:
        statements: list[str] = []
        current: list[str] = []
        quote: str | None = None
        for char in self.text:
            current.append(char)
            if char in {"'", '"'}:
                quote = None if quote == char else char if quote is None else quote
            if char == ";" and quote is None:
                statement = "".join(current).strip()
                if statement:
                    statements.append(statement)
                current = []
        remainder = "".join(current).strip()
        if remainder:
            statements.append(remainder)
        return statements

    def _strip_comments(self, text: str) -> str:
        text = re.sub(r"--.*?$", "", text, flags=re.MULTILINE)
        return re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)


class ESQLASTParser:
    statement_keywords = dict(_STATEMENT_KEYWORD_PAIRS)

    def __init__(self, text: str) -> None:
        self.text = self._strip_module_wrapper(text)

    def parse(self) -> list[ESQLStatement]:
        root: list[ESQLStatement] = []
        stack: list[ESQLStatement] = []
        for raw_statement in ESQLTokenizer(self._preprocess(self.text)).statements():
            statement = self._statement(raw_statement)
            upper = statement.text.upper()
            if any(upper.startswith(prefix) for prefix in _END_BLOCK_PREFIXES):
                if stack:
                    stack.pop()
                continue
            if re.match(r"^END\b", upper):
                if stack:
                    stack.pop()
                continue
            if upper in {"BEGIN", "BEGIN;"}:
                continue
            target_list = stack[-1].children if stack else root
            target_list.append(statement)
            for embedded in self._embedded_statements(raw_statement):
                target_list.append(embedded)
            if statement.statement_type in _BRANCH_STATEMENT_TYPES:
                stack.append(statement)
        return root

    def _strip_module_wrapper(self, text: str) -> str:
        match = re.search(
            r"CREATE\s+(?:COMPUTE\s+)?MODULE\s+\S+\s*(.*)\s+END\s+MODULE\s*;?\s*$",
            text,
            re.IGNORECASE | re.DOTALL,
        )
        if match:
            return match.group(1).strip()
        return text

    def _preprocess(self, text: str) -> str:
        text = re.sub(r"\bBEGIN\b", "BEGIN;", text, flags=re.IGNORECASE)
        text = re.sub(
            r"\bEND\s+(IF|CASE|WHILE|LOOP|REPEAT|FOR|MODULE|HANDLER)\b",
            r"END \1;",
            text,
            flags=re.IGNORECASE,
        )
        return text

    def _statement(self, raw: str) -> ESQLStatement:
        text = self._compact(raw)
        statement_type = self._type(text)
        target, expression, condition = self._parts(statement_type, text)
        variables = self._references(text)
        return ESQLStatement(
            statement_type=statement_type,
            text=text,
            target=target,
            expression=expression,
            condition=condition,
            variables=variables,
        )

    def _type(self, text: str) -> str:
        upper = text.upper()
        if re.search(r"\bCREATE\s+(?:FIELD\s+)?\S+\s+PARSE\b", upper):
            return "CREATE_PARSE"
        for keyword, statement_type in _STATEMENT_KEYWORD_PAIRS:
            if upper.startswith(keyword):
                return statement_type
        return "RAW"

    def _parts(self, statement_type: str, text: str) -> tuple[str | None, str | None, str | None]:
        if statement_type == "SET":
            return self._assignment(text, r"SET\s+(.+?)\s*=\s*(.+);?$")
        if statement_type == "DECLARE":
            match = re.match(
                r"DECLARE\s+([A-Za-z_][\w]*)\s+(?:REFERENCE\s+TO\s+)?(.*?);?$",
                text,
                re.IGNORECASE,
            )
            return (match.group(1), match.group(2), None) if match else (None, text, None)
        if statement_type in {"CREATE_FIELD", "DELETE_FIELD"}:
            match = re.match(r"(?:CREATE|DELETE)\s+FIELD\s+(.+?)(?:\s+VALUE\s+(.+))?;?$", text, re.IGNORECASE)
            if match:
                return match.group(1), match.group(2) if match.lastindex and match.lastindex >= 2 else None, None
            return None, text, None
        if statement_type in {
            "CREATE_LASTCHILD",
            "CREATE_FIRSTCHILD",
            "CREATE_NEXTSIBLING",
            "CREATE_PREVIOUSSIBLING",
        }:
            return self._create_tree_element_parts(text)
        if statement_type == "CREATE_PARSE":
            match = re.match(
                r"CREATE\s+(?:FIELD\s+)?(.+?)\s+PARSE\s+(.+?)\s+(XMLNSC|JSON|BLOB|MRM|DFDL)\b",
                text,
                re.IGNORECASE,
            )
            if match:
                return match.group(1).strip(), match.group(2).strip(), match.group(3).upper()
            return None, text, None
        if statement_type == "MOVE":
            match = re.match(r"MOVE\s+(.+?)\s+TO\s+(.+?);?$", text, re.IGNORECASE)
            if match:
                return match.group(2).strip().rstrip(";"), match.group(1).strip().rstrip(";"), None
            return None, text, None
        if statement_type in {"CREATE_FUNCTION", "CREATE_PROCEDURE"}:
            match = re.match(r"CREATE\s+(?:FUNCTION|PROCEDURE)\s+([A-Za-z_][\w.]*)", text, re.IGNORECASE)
            return (match.group(1) if match else None, None, None)
        if statement_type in {"IF", "ELSEIF", "WHILE", "FOR", "WHEN"}:
            condition = re.sub(r"^(IF|ELSEIF|WHILE|FOR|WHEN)\s+", "", text, flags=re.IGNORECASE)
            condition = re.sub(r"\s+THEN;?$|\s+DO;?$", "", condition, flags=re.IGNORECASE)
            return None, None, condition
        if statement_type == "RETURN":
            return None, re.sub(r"^RETURN\s+", "", text, flags=re.IGNORECASE).rstrip(";"), None
        if statement_type in {"SIGNAL", "RESIGNAL"}:
            expr = re.sub(r"^(?:SIGNAL|RESIGNAL)\s+", "", text, flags=re.IGNORECASE).rstrip(";")
            return None, expr, None
        if statement_type in {"LEAVE", "ITERATE"}:
            expr = re.sub(r"^(?:LEAVE|ITERATE)\b\s*", "", text, flags=re.IGNORECASE).rstrip(";")
            return None, expr or None, None
        if statement_type == "PROPAGATE":
            return None, text.rstrip(";"), None
        if statement_type in {"CALL", "PASSTHRU", "SELECT", "INSERT", "UPDATE", "DELETE", "THROW"}:
            return None, text.rstrip(";"), None
        if statement_type == "BROKER_SCHEMA":
            match = re.match(r"BROKER\s+SCHEMA\s+(.+?);?$", text, re.IGNORECASE)
            return (match.group(1).strip() if match else None, None, None)
        return None, text, None

    def _create_tree_element_parts(self, text: str) -> tuple[str | None, str | None, str | None]:
        match = re.match(
            r"CREATE\s+(?:LASTCHILD|FIRSTCHILD|NEXTSIBLING|PREVIOUSSIBLING)\s+OF\s+"
            r"(.+?)(?:\s+TYPE\s+(\S+))?(?:\s+NAME\s+('[^']*'|\S+))?(?:\s+VALUE\s+(.+?))?;?$",
            text,
            re.IGNORECASE,
        )
        if not match:
            return None, text, None
        parent = match.group(1).strip()
        value = match.group(4).strip() if match.lastindex and match.group(4) else None
        type_name = match.group(2)
        name = match.group(3)
        meta_parts = [part for part in (type_name, name) if part]
        expression = value or (" ".join(meta_parts) if meta_parts else None)
        return parent, expression, None

    def _assignment(self, text: str, pattern: str) -> tuple[str | None, str | None, str | None]:
        match = re.match(pattern, text, re.IGNORECASE)
        if not match:
            return None, text, None
        return match.group(1).strip(), match.group(2).rstrip(";").strip(), None

    def _references(self, text: str) -> dict[str, bool]:
        upper = text.upper()
        return {
            "InputRoot": "INPUTROOT" in upper,
            "OutputRoot": "OUTPUTROOT" in upper,
            "Environment": "ENVIRONMENT" in upper,
            "LocalEnvironment": "LOCALENVIRONMENT" in upper,
            "Shared": "SHARED" in upper or "SHARED ROW" in upper,
            "MQMD": "MQMD" in upper,
            "HTTPInputHeader": "HTTPINPUTHEADER" in upper,
            "XMLNS": "XMLNS" in upper or "XMLNSC" in upper,
            "JSON": "JSON" in upper,
            "BLOB": "BLOB" in upper,
            "MRM": "MRM" in upper,
            "DFDL": "DFDL" in upper,
        }

    def _embedded_statements(self, text: str) -> list[ESQLStatement]:
        if re.match(
            r"\s*(SET|DECLARE|RETURN|CALL|PROPAGATE|THROW|MOVE|CREATE|DELETE|SIGNAL|RESIGNAL)\b",
            text,
            re.IGNORECASE,
        ):
            return []
        embedded: list[ESQLStatement] = []
        pattern = (
            r"\b(SET|DECLARE|RETURN|CALL|PROPAGATE|THROW|MOVE|"
            r"CREATE\s+(?:FIELD|LASTCHILD|FIRSTCHILD)|DELETE\s+FIELD|SIGNAL|RESIGNAL)\b\s+.*?;"
        )
        for match in re.finditer(pattern, text, re.IGNORECASE | re.DOTALL):
            embedded.append(self._statement(match.group(0)))
        return embedded

    def _compact(self, value: str) -> str:
        return re.sub(r"\s+", " ", value).strip()
