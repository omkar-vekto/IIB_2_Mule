from __future__ import annotations

from pathlib import Path

from migration.iib.ir.iib_ir_models import Flow
from migration.iib.parsers.msgflow_parser import MsgflowParser


class SubflowParser:
    def __init__(self) -> None:
        self._delegate = MsgflowParser()

    def parse(self, path: Path) -> Flow:
        flow = self._delegate.parse(path)
        flow.name = flow.name or path.stem
        flow.source_file = str(path)
        flow.source = "IIB_SUBFLOW"
        return flow
