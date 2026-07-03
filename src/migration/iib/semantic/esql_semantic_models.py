"""ESQL semantic analysis models."""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class SymbolKind(str, Enum):
    VARIABLE = "variable"
    CONSTANT = "constant"
    ROW = "row"
    FIELD = "field"
    FUNCTION = "function"
    PROCEDURE = "procedure"
    MODULE = "module"
    SHARED = "shared"
    MESSAGE_TREE = "message_tree"
    REFERENCE = "reference"


class TreeNamespace(str, Enum):
    INPUT_ROOT = "InputRoot"
    OUTPUT_ROOT = "OutputRoot"
    ENVIRONMENT = "Environment"
    LOCAL_ENVIRONMENT = "LocalEnvironment"
    INPUT_LOCAL_ENVIRONMENT = "InputLocalEnvironment"
    EXCEPTION_LIST = "ExceptionList"
    SHARED = "Shared"
    MQMD = "MQMD"
    PROPERTIES = "Properties"


class Symbol(BaseModel):
    name: str
    kind: SymbolKind
    scope_id: str
    declared_at: int | None = None
    type_hint: str = ""
    namespace: str | None = None
    is_write: bool = False


class StatementSemantics(BaseModel):
    statement_index: int
    statement_kind: str
    read_set: list[str] = Field(default_factory=list)
    write_set: list[str] = Field(default_factory=list)
    tree_reads: list[str] = Field(default_factory=list)
    tree_writes: list[str] = Field(default_factory=list)
    referenced_symbols: list[str] = Field(default_factory=list)
    unresolved_references: list[str] = Field(default_factory=list)
    side_effects: list[str] = Field(default_factory=list)
    control_successors: list[int] = Field(default_factory=list)
    control_predecessors: list[int] = Field(default_factory=list)
    data_dependencies: list[int] = Field(default_factory=list)
    reachable: bool = True
    is_dead_code: bool = False


class ESQLSemanticAnalysis(BaseModel):
    module_name: str = ""
    routine_name: str = ""
    symbols: list[Symbol] = Field(default_factory=list)
    statements: list[StatementSemantics] = Field(default_factory=list)
    unresolved_references: list[str] = Field(default_factory=list)
    dead_code_indices: list[int] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    def for_index(self, index: int) -> StatementSemantics | None:
        for item in self.statements:
            if item.statement_index == index:
                return item
        return None

    def merged_reads(self, indices: list[int]) -> list[str]:
        result: list[str] = []
        for index in indices:
            item = self.for_index(index)
            if item:
                result.extend(item.read_set)
                result.extend(item.tree_reads)
        return sorted(set(result))

    def merged_writes(self, indices: list[int]) -> list[str]:
        result: list[str] = []
        for index in indices:
            item = self.for_index(index)
            if item:
                result.extend(item.write_set)
                result.extend(item.tree_writes)
        return sorted(set(result))

    def merged_side_effects(self, indices: list[int]) -> list[str]:
        result: list[str] = []
        for index in indices:
            item = self.for_index(index)
            if item:
                result.extend(item.side_effects)
        return sorted(set(result))
