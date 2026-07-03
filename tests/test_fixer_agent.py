from __future__ import annotations

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from migration.iib.agents.fixer_agent import FixerAgent
from migration.iib.ir.iib_ir_models import ValidationErrorDetail


def test_fixer_groups_duplicate_errors_by_artifact() -> None:
    errors = [
        ValidationErrorDetail(artifact="flow.xml", message="Broken flow-ref: x"),
        ValidationErrorDetail(artifact="flow.xml", message="Broken flow-ref: x"),
        ValidationErrorDetail(artifact="flow.xml", message="Broken flow-ref: y"),
    ]

    grouped = FixerAgent()._group_errors(errors)

    assert list(grouped) == ["flow.xml"]
    assert len(grouped["flow.xml"]) == 2
