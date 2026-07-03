"""IBM Graphical Data Mapping (.map / .xml) parser.

IBM uses .map or .msgmap files (XML-based) to describe graphical data mappings.
This parser extracts Move, Assign, Concat, SubString, If/ForEach, Lookup
operations and converts them to a DataWeave-ready intermediate representation.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any
import xml.etree.ElementTree as ET


class MappingParser:
    """Parse IBM graphical mapping files into structured mapping IR."""

    NAMESPACE_PATTERNS = [
        r"http://www\.ibm\.com/",
        r"MappingDeclaration",
        r"DataMapping",
    ]

    def parse(self, path: str | Path) -> dict[str, Any]:
        path = Path(path)
        content = path.read_text(encoding="utf-8", errors="replace")
        return self.parse_content(content, str(path))

    def parse_content(self, content: str, source: str = "") -> dict[str, Any]:
        result: dict[str, Any] = {
            "source": source,
            "moves": [],
            "assigns": [],
            "concats": [],
            "substrings": [],
            "conditionals": [],
            "for_each": [],
            "lookups": [],
            "custom_xpath": [],
            "custom_java": [],
        }
        try:
            root = ET.fromstring(content)
            self._parse_element(root, result)
        except ET.ParseError:
            # Try to extract mapping info from raw content
            result.update(self._parse_raw(content))
        return result

    def _parse_element(self, element: ET.Element, result: dict, context: dict | None = None) -> None:
        tag = element.tag.split("}")[-1] if "}" in element.tag else element.tag
        tag_lower = tag.lower()

        if "assignop" in tag_lower or "assign" in tag_lower:
            op = self._extract_assign(element)
            if op:
                result["assigns"].append(op)
        elif "concatop" in tag_lower or "concat" in tag_lower:
            op = self._extract_concat(element)
            if op:
                result["concats"].append(op)
        elif "substrop" in tag_lower or "substring" in tag_lower:
            op = self._extract_substring(element)
            if op:
                result["substrings"].append(op)
        elif "ifelseop" in tag_lower or ("if" in tag_lower and "op" in tag_lower):
            op = self._extract_conditional(element)
            if op:
                result["conditionals"].append(op)
        elif "foreachop" in tag_lower or "foreach" in tag_lower:
            op = self._extract_foreach(element)
            if op:
                result["for_each"].append(op)
        elif "lookupop" in tag_lower or "lookup" in tag_lower:
            op = self._extract_lookup(element)
            if op:
                result["lookups"].append(op)
        elif "xpathop" in tag_lower or "xpath" in tag_lower:
            op = self._extract_xpath(element)
            if op:
                result["custom_xpath"].append(op)
        elif "javaop" in tag_lower or ("java" in tag_lower and "op" in tag_lower):
            op = self._extract_java(element)
            if op:
                result["custom_java"].append(op)
        elif "moveop" in tag_lower or "move" in tag_lower or "fieldmap" in tag_lower:
            op = self._extract_move(element)
            if op:
                result["moves"].append(op)
        else:
            # Heuristic: if it has source/target attributes, treat as move
            src = element.get("source") or element.get("sourceName") or element.get("inputField")
            tgt = element.get("target") or element.get("targetName") or element.get("outputField")
            if src and tgt:
                result["moves"].append({"source": src, "target": tgt})

        # Recurse
        for child in element:
            self._parse_element(child, result, context)

    # ------------------------------------------------------------------
    # Operation extractors
    # ------------------------------------------------------------------
    def _extract_move(self, elem: ET.Element) -> dict | None:
        src = (elem.get("sourceField") or elem.get("source") or
               elem.get("inputField") or elem.get("from") or "").strip()
        tgt = (elem.get("targetField") or elem.get("target") or
               elem.get("outputField") or elem.get("to") or "").strip()
        if src and tgt:
            return {"source": self._clean_path(src), "target": self._clean_path(tgt)}
        return None

    def _extract_assign(self, elem: ET.Element) -> dict | None:
        tgt = (elem.get("targetField") or elem.get("target") or "").strip()
        val = (elem.get("value") or elem.get("literal") or elem.text or "").strip()
        if tgt:
            return {"target": self._clean_path(tgt), "value": val}
        return None

    def _extract_concat(self, elem: ET.Element) -> dict | None:
        tgt = (elem.get("targetField") or elem.get("target") or "").strip()
        sources: list[str] = []
        for child in elem:
            src = child.get("sourceField") or child.get("source") or child.get("field") or ""
            if src:
                sources.append(self._clean_path(src))
        if not sources:
            raw = elem.get("sources") or elem.get("inputs") or ""
            sources = [self._clean_path(s.strip()) for s in raw.split(",") if s.strip()]
        sep = elem.get("separator") or elem.get("sep") or ""
        if tgt and sources:
            return {"target": self._clean_path(tgt), "sources": sources, "separator": sep}
        return None

    def _extract_substring(self, elem: ET.Element) -> dict | None:
        tgt = (elem.get("targetField") or elem.get("target") or "").strip()
        src = (elem.get("sourceField") or elem.get("source") or "").strip()
        start = elem.get("startPos") or elem.get("start") or "1"
        length = elem.get("length") or elem.get("len") or ""
        if tgt and src:
            return {
                "target": self._clean_path(tgt),
                "source": self._clean_path(src),
                "start": start,
                "length": length,
            }
        return None

    def _extract_conditional(self, elem: ET.Element) -> dict | None:
        tgt = (elem.get("targetField") or elem.get("target") or "").strip()
        cond_field = elem.get("conditionField") or elem.get("condition") or ""
        operator = elem.get("operator") or "=="
        cond_val = elem.get("conditionValue") or elem.get("value") or ""
        true_val = elem.get("trueValue") or elem.get("true") or ""
        false_val = elem.get("falseValue") or elem.get("false") or ""
        if tgt:
            return {
                "target": self._clean_path(tgt),
                "condition_field": self._clean_path(cond_field),
                "operator": operator,
                "condition_value": cond_val,
                "true_value": {"source": self._clean_path(true_val)} if true_val else {"value": "null"},
                "false_value": {"source": self._clean_path(false_val)} if false_val else {"value": "null"},
            }
        return None

    def _extract_foreach(self, elem: ET.Element) -> dict | None:
        tgt = (elem.get("targetField") or elem.get("target") or "").strip()
        src = (elem.get("sourceField") or elem.get("source") or "").strip()
        body: list[dict] = []
        for child in elem:
            move = self._extract_move(child)
            if move:
                body.append(move)
        if src and tgt:
            return {"source": self._clean_path(src), "target": self._clean_path(tgt), "body": body}
        return None

    def _extract_lookup(self, elem: ET.Element) -> dict | None:
        tgt = (elem.get("targetField") or elem.get("target") or "").strip()
        lookup_type = elem.get("lookupType") or elem.get("type") or "database"
        src = elem.get("lookupSource") or elem.get("source") or ""
        key = elem.get("keyField") or elem.get("key") or ""
        return_field = elem.get("returnField") or elem.get("return") or ""
        if tgt:
            return {
                "target": self._clean_path(tgt),
                "lookup_type": lookup_type,
                "source": src,
                "key": self._clean_path(key),
                "return_field": return_field,
                "mule_note": "Replace with db:select + set-variable",
            }
        return None

    def _extract_xpath(self, elem: ET.Element) -> dict | None:
        tgt = (elem.get("targetField") or elem.get("target") or "").strip()
        xpath = elem.get("xpathExpression") or elem.get("xpath") or ""
        if tgt and xpath:
            return {
                "target": self._clean_path(tgt),
                "xpath": xpath,
                "dw_equivalent": self._xpath_to_dw(xpath),
            }
        return None

    def _extract_java(self, elem: ET.Element) -> dict | None:
        tgt = (elem.get("targetField") or elem.get("target") or "").strip()
        java_class = elem.get("javaClass") or elem.get("class") or ""
        method = elem.get("method") or elem.get("javaMethod") or ""
        if tgt:
            return {
                "target": self._clean_path(tgt),
                "java_class": java_class,
                "method": method,
                "mule_note": f"Migrate to java:invoke-static or DataWeave custom function",
            }
        return None

    # ------------------------------------------------------------------
    # Fallback raw parsing
    # ------------------------------------------------------------------
    def _parse_raw(self, content: str) -> dict:
        """Attempt regex-based extraction when XML parse fails."""
        result: dict[str, Any] = {"moves": [], "assigns": []}
        move_pattern = re.compile(r'source[^"]*"([^"]+)"[^>]*target[^"]*"([^"]+)"', re.IGNORECASE)
        for m in move_pattern.finditer(content):
            result["moves"].append({
                "source": self._clean_path(m.group(1)),
                "target": self._clean_path(m.group(2)),
            })
        return result

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _clean_path(path: str) -> str:
        """Normalize IBM mapping path to simple field name."""
        for prefix in ("$SourceMessage/", "$TargetMessage/", "InputRoot.JSON.Data.",
                       "InputRoot.XMLNSC.", "OutputRoot.JSON.Data.", "OutputRoot.XMLNSC.", "/"):
            path = path.replace(prefix, "")
        return path.replace("/", ".").strip(".")

    @staticmethod
    def _xpath_to_dw(xpath: str) -> str:
        """Convert a simple XPath to DataWeave selector (best-effort)."""
        dw = xpath.strip()
        dw = re.sub(r"^/+", "", dw)
        dw = re.sub(r"/+", ".", dw)
        dw = re.sub(r"\[(\d+)\]", r"[\1 - 1]", dw)  # XPath 1-based → DW 0-based
        dw = re.sub(r"\[@(\w+)='([^']+)'\]", r" filter ($.\\1 == '\\2')", dw)
        return f"payload.{dw}" if not dw.startswith("payload") else dw
