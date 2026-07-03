"""Migration context passed to conversion engines."""
from __future__ import annotations

from dataclasses import dataclass, field

from migration.iib.generators.mule_names import MuleNames
from migration.iib.ir.iib_ir_models import MigrationProject
from migration.iib.knowledge.registry import KnowledgeRegistry


@dataclass
class MigrationContext:
    project: MigrationProject
    ace_version: str = "12"
    names: MuleNames | None = None
    registry: KnowledgeRegistry | None = None
    metadata: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.names is None:
            self.names = MuleNames(self.project)
        if self.registry is None:
            from migration.iib.knowledge.loader import KnowledgeLoader

            self.registry = KnowledgeLoader().registry
