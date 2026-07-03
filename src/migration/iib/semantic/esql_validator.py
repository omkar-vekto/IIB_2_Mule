"""Validate ESQL statements for coverage gaps and manual-review requirements."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from migration.iib.ir.iib_ir_models import ESQLStatement
from migration.iib.semantic.esql_coverage import coverage_status, load_esql_coverage
from migration.iib.semantic.semantic_analyzer import effective_kind

_FUNC_PATTERN = re.compile(r"\b([A-Z][A-Z0-9_]*)\s*\(", re.MULTILINE)
_TREE_ROOTS = ("InputRoot", "OutputRoot", "Environment", "Shared", "BLOB", "MRM", "DFDL")


@dataclass
class ESQLValidationIssue:
    severity: str
    category: str
    construct: str
    message: str
    statement_index: int = -1
    source_text: str = ""


@dataclass
class ESQLValidationResult:
    supported: bool = True
    partial: bool = False
    requires_manual_review: bool = False
    issues: list[ESQLValidationIssue] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "supported": self.supported,
            "partial": self.partial,
            "requires_manual_review": self.requires_manual_review,
            "issues": [
                {
                    "severity": issue.severity,
                    "category": issue.category,
                    "construct": issue.construct,
                    "message": issue.message,
                    "statement_index": issue.statement_index,
                    "source_text": issue.source_text[:120],
                }
                for issue in self.issues
            ],
        }


def validate_statements(statements: list[ESQLStatement]) -> ESQLValidationResult:
    result = ESQLValidationResult()
    coverage = load_esql_coverage()

    def walk(stmts: list[ESQLStatement], base_index: int = 0) -> None:
        for offset, statement in enumerate(stmts):
            index = base_index + offset
            kind = effective_kind(statement)
            text = statement.text or statement.expression or ""
            status = coverage.get("statements", {}).get(kind, "unsupported")
            if kind == "RAW":
                result.supported = False
                result.issues.append(
                    ESQLValidationIssue(
                        severity="error",
                        category="statement",
                        construct=kind,
                        message="Unrecognized ESQL statement — parser returned RAW",
                        statement_index=index,
                        source_text=text,
                    )
                )
            elif status == "unsupported":
                result.supported = False
                result.issues.append(
                    ESQLValidationIssue(
                        severity="error",
                        category="statement",
                        construct=kind,
                        message=f"Statement kind '{kind}' is not yet supported",
                        statement_index=index,
                        source_text=text,
                    )
                )
            elif status == "partial":
                result.partial = True
                result.issues.append(
                    ESQLValidationIssue(
                        severity="warning",
                        category="statement",
                        construct=kind,
                        message=f"Statement kind '{kind}' has partial translation coverage",
                        statement_index=index,
                        source_text=text,
                    )
                )
            elif status == "manual_review":
                result.requires_manual_review = True
                result.partial = True
                result.issues.append(
                    ESQLValidationIssue(
                        severity="warning",
                        category="statement",
                        construct=kind,
                        message=f"Statement kind '{kind}' requires manual review",
                        statement_index=index,
                        source_text=text,
                    )
                )

            for func_match in _FUNC_PATTERN.finditer(text):
                func_name = func_match.group(1)
                func_status = coverage_status("functions", func_name)
                if func_status == "unsupported":
                    result.partial = True
                    result.issues.append(
                        ESQLValidationIssue(
                            severity="warning",
                            category="function",
                            construct=func_name,
                            message=f"Function '{func_name}' has no deterministic DataWeave mapping",
                            statement_index=index,
                            source_text=text,
                        )
                    )
                elif func_status == "manual_review":
                    result.requires_manual_review = True
                    result.partial = True

            upper = text.upper()
            for root in _TREE_ROOTS:
                if root.upper() in upper:
                    tree_status = coverage_status("message_trees", root)
                    if tree_status in {"manual_review", "unsupported"}:
                        result.requires_manual_review = tree_status == "manual_review"
                        result.partial = True

            if statement.children:
                walk(statement.children, index)

    walk(statements)
    if result.issues:
        result.supported = result.supported and not any(issue.severity == "error" for issue in result.issues)
    return result
