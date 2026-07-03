"""ESQL expression helpers shared by generators and renderers."""
from __future__ import annotations

import re


def esql_to_dw_simple(expr: str) -> str:
    """Lightweight ESQL→DW expression conversion for routing conditions."""
    if not expr:
        return "payload != null"
    expr = re.sub(r"\bAND\b", "and", expr, flags=re.IGNORECASE)
    expr = re.sub(r"\bOR\b", "or", expr, flags=re.IGNORECASE)
    expr = re.sub(r"\bNOT\b", "not", expr, flags=re.IGNORECASE)
    expr = re.sub(r"\bIS NULL\b", "== null", expr, flags=re.IGNORECASE)
    expr = re.sub(r"\bIS NOT NULL\b", "!= null", expr, flags=re.IGNORECASE)
    expr = re.sub(r"InputRoot\.(?:JSON\.Data|XMLNSC|XMLNS)\.", "payload.", expr)
    return expr.replace("||", "++")
