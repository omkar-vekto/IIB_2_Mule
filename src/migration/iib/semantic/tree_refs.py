"""Message tree and reference extraction from ESQL text."""
from __future__ import annotations

import re

TREE_ROOTS = (
    "InputRoot",
    "OutputRoot",
    "Environment",
    "LocalEnvironment",
    "InputLocalEnvironment",
    "ExceptionList",
    "Shared",
    "MQMD",
    "Properties",
)

TREE_ROOT_PATTERN = re.compile(
    r"\b(" + "|".join(TREE_ROOTS) + r")(?:\.[A-Za-z_][\w.]*)?",
    re.IGNORECASE,
)

IDENTIFIER_PATTERN = re.compile(r"\b([A-Za-z_][\w]*)\b")

JAVA_CALL_PATTERN = re.compile(r"\b(com\.[a-z][\w.]*)\s*\(", re.IGNORECASE)

PASSTHRU_PATTERN = re.compile(r"\bPASSTHRU\s*\(", re.IGNORECASE)
PROPAGATE_PATTERN = re.compile(r"\bPROPAGATE\b", re.IGNORECASE)
DESTINATION_PATTERN = re.compile(r"\bDestination\.(MQ|HTTP|REST|SOAP)\b", re.IGNORECASE)
MOVE_PATTERN = re.compile(r"\bMOVE\s+(.+?)\s+TO\s+(.+)", re.IGNORECASE)
CREATE_TREE_PATTERN = re.compile(
    r"\bCREATE\s+(?:FIELD|LASTCHILD|FIRSTCHILD|NEXTSIBLING|PREVIOUSSIBLING)\s+OF\s+([A-Za-z_][\w.]*)",
    re.IGNORECASE,
)
DELETE_FIELD_PATTERN = re.compile(r"\bDELETE\s+FIELD\s+([A-Za-z_][\w.]*)", re.IGNORECASE)
CREATE_PARSE_PATTERN = re.compile(r"\bCREATE\s+(?:FIELD\s+)?([A-Za-z_][\w.]*)\s+PARSE\b", re.IGNORECASE)

TREE_WRITE_KINDS = {
    "SET",
    "MOVE",
    "CREATE_FIELD",
    "CREATE_LASTCHILD",
    "CREATE_FIRSTCHILD",
    "CREATE_NEXTSIBLING",
    "CREATE_PREVIOUSSIBLING",
    "CREATE_PARSE",
    "DELETE_FIELD",
}


def normalize_tree_ref(ref: str) -> str:
    ref = ref.strip().rstrip(";")
    parts = ref.split(".")
    if not parts:
        return ref
    root = parts[0]
    mapping = {
        "inputroot": "InputRoot",
        "outputroot": "OutputRoot",
        "environment": "Environment",
        "localenvironment": "LocalEnvironment",
        "inputlocalenvironment": "InputLocalEnvironment",
        "exceptionlist": "ExceptionList",
        "shared": "Shared",
        "mqmd": "MQMD",
        "properties": "Properties",
    }
    parts[0] = mapping.get(root.lower(), root[:1].upper() + root[1:] if root else root)
    return ".".join(parts)


def extract_tree_refs(text: str) -> tuple[list[str], list[str]]:
    """Return (reads, writes) tree references from statement text."""
    reads: list[str] = []
    writes: list[str] = []
    known_roots = {root.lower() for root in TREE_ROOTS}
    set_match = re.match(r"SET\s+([A-Za-z_][\w.]*)\s*=", text.strip(), re.IGNORECASE)
    if set_match:
        target = normalize_tree_ref(set_match.group(1))
        if target.split(".")[0].lower() in known_roots:
            writes.append(target)
    move_match = MOVE_PATTERN.search(text)
    if move_match:
        dest = normalize_tree_ref(move_match.group(2).strip())
        src = normalize_tree_ref(move_match.group(1).strip())
        if dest.split(".")[0].lower() in known_roots:
            writes.append(dest)
        if src.split(".")[0].lower() in known_roots:
            reads.append(src)
    for pattern in (CREATE_TREE_PATTERN, DELETE_FIELD_PATTERN, CREATE_PARSE_PATTERN):
        for match in pattern.finditer(text):
            ref = normalize_tree_ref(match.group(1))
            if ref.split(".")[0].lower() in known_roots:
                writes.append(ref)
    for match in TREE_ROOT_PATTERN.finditer(text):
        ref = normalize_tree_ref(match.group(0))
        if ref.split(".")[0].lower() not in known_roots:
            continue
        if writes and ref == writes[0]:
            continue
        if ref not in writes:
            reads.append(ref)
    return sorted(set(reads)), sorted(set(writes))


def extract_identifiers(text: str) -> list[str]:
    return IDENTIFIER_PATTERN.findall(text)


def detect_side_effects(text: str, kind: str) -> list[str]:
    effects: list[str] = []
    upper = text.upper()
    kind_upper = kind.upper()
    if PASSTHRU_PATTERN.search(text) or kind_upper in {"SELECT", "INSERT", "UPDATE", "DELETE", "CALL"}:
        effects.append("database")
    if JAVA_CALL_PATTERN.search(text):
        effects.append("java")
    if DESTINATION_PATTERN.search(text) or "MQPUT" in upper or "MQGET" in upper:
        effects.append("transport")
    if "HTTP" in upper and kind_upper in {"CALL", "SET"}:
        effects.append("http")
    if PROPAGATE_PATTERN.search(text) or kind_upper == "PROPAGATE":
        effects.append("propagate")
    if kind_upper in {"THROW", "SIGNAL", "RESIGNAL"}:
        effects.append("exception")
    if kind_upper == "SET" and "ENVIRONMENT." in upper:
        effects.append("environment_write")
    if kind_upper == "SET" and "OUTPUTROOT." in upper:
        effects.append("output_tree_write")
    if kind_upper in TREE_WRITE_KINDS and "OUTPUTROOT." in upper:
        effects.append("output_tree_write")
    if kind_upper == "MOVE":
        effects.append("tree_move")
    if kind_upper == "CREATE_PARSE":
        effects.append("parse")
    if kind_upper in {"LEAVE", "ITERATE"}:
        effects.append("loop_control")
    if "SHARED." in upper or "SHARED ROW" in upper:
        effects.append("shared_state")
    return effects
