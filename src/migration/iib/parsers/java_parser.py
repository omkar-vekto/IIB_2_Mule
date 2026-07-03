from __future__ import annotations

import re
from pathlib import Path


class JavaParser:
    class_pattern = re.compile(r"\b(?:public\s+)?(?:final\s+)?class\s+([A-Za-z_][\w]*)")
    method_pattern = re.compile(r"\b(?:public|protected|private)\s+(?:static\s+)?[\w<>\[\], ?]+\s+([A-Za-z_][\w]*)\s*\(")
    package_pattern = re.compile(r"\bpackage\s+([\w.]+)\s*;")
    import_pattern = re.compile(r"^\s*import\s+([\w.*]+)\s*;", re.MULTILINE)

    def parse(self, path: Path) -> dict[str, object]:
        text = path.read_text(encoding="utf-8", errors="ignore")
        package = self._first(self.package_pattern, text)
        imports = sorted(set(self.import_pattern.findall(text)))
        uses_mb_api = any(token in text for token in ("com.ibm.broker", "MbMessage", "MbElement", "MbBroker", "MbOutputTerminal"))
        return {
            "source_file": str(path),
            "package": package,
            "classes": self.class_pattern.findall(text),
            "methods": sorted(set(self.method_pattern.findall(text))),
            "imports": imports,
            "uses_mb_api": uses_mb_api,
            "remediation_notes": self._remediation_notes(text, imports),
        }

    def _first(self, pattern: re.Pattern[str], text: str) -> str | None:
        match = pattern.search(text)
        return match.group(1) if match else None

    def _remediation_notes(self, text: str, imports: list[str]) -> list[str]:
        notes: list[str] = []
        if any(item.startswith("com.ibm.broker") for item in imports):
            notes.append("IBM broker imports must be replaced with Mule Java SDK/DataWeave-compatible payload APIs.")
        if "MbMessage" in text:
            notes.append("MbMessage tree manipulation requires manual conversion to Mule event payload/attributes.")
        if "MbElement" in text:
            notes.append("MbElement navigation requires mapping to JSON/XML object traversal in DataWeave or Java.")
        if "evaluate(" in text:
            notes.append("evaluate() entrypoint should be wrapped by a Mule Java module operation.")
        return notes
