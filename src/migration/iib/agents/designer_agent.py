from __future__ import annotations

import logging

from core.llm.llm_client import LLMClient
from migration.iib.ir.iib_ir_models import MigrationProject

logger = logging.getLogger(__name__)


class DesignerAgent:
    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self.llm_client = llm_client or LLMClient()

    async def design(self, project: MigrationProject) -> dict[str, object]:
        logger.info(
            "[design] Requesting design guidance for %s flow(s), %s transformation(s), %s schema(s)",
            len(project.flows),
            len(project.transformations),
            len(project.schemas),
        )
        fallback = {
            "architecture": "One Mule application with flows mirroring IIB message flows and shared DataWeave transformations.",
            "connector_strategy": sorted({connector.connector_type for connector in project.connectors}),
            "schema_strategy": "Generate RAML 1.0 DataTypes from XSD and API resources from WSDL operations.",
            "notes": ["Review JavaCompute nodes manually where IBM broker APIs are used."],
        }
        design = await self.llm_client.complete_json(
            "You are an IBM ACE/IIB to Mule 4 migration architect. Return concise JSON only.",
            f"Create Mule 4 design decisions for this IIB IR:\n{project.model_dump_json(indent=2)}",
            fallback=fallback,
        )
        logger.info("[design] Design guidance received")
        return design
