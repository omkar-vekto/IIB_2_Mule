"""Knowledge base for IIB → Mule 4 migration."""

from migration.iib.knowledge.loader import KnowledgeLoader
from migration.iib.knowledge.models import (
    ArtifactType,
    AutomationLevel,
    ConversionPlan,
    KnowledgeEntry,
    PaletteKnowledgeEntry,
)
from migration.iib.knowledge.registry import KnowledgeRegistry

__all__ = [
    "ArtifactType",
    "AutomationLevel",
    "ConversionPlan",
    "KnowledgeEntry",
    "KnowledgeLoader",
    "KnowledgeRegistry",
    "PaletteKnowledgeEntry",
]
