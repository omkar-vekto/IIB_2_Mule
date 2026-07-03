from __future__ import annotations

import re

from migration.iib.ir.iib_ir_models import MigrationProject, MigrationTask


class PlannerAgent:
    def plan(self, project: MigrationProject) -> list[MigrationTask]:
        tasks: list[MigrationTask] = [
            MigrationTask(id="scaffold", type="PROJECT_SCAFFOLD", source=project.project_path, target_artifact="mule-artifact.json"),
            MigrationTask(id="pom", type="POM_GENERATION", source=project.project_path, target_artifact="pom.xml", dependencies=["scaffold"]),
            MigrationTask(id="global-config", type="GLOBAL_CONFIG", source=project.project_path, target_artifact="src/main/mule/global-config.xml", dependencies=["scaffold"]),
            MigrationTask(id="properties", type="PROPERTIES_MIGRATION", source=project.project_path, target_artifact="src/main/resources/application.yaml", dependencies=["scaffold"]),
        ]
        for flow in project.flows:
            tasks.append(
                MigrationTask(
                    id=f"flow:{flow.name}",
                    type="MSGFLOW_CONVERSION",
                    source=flow.source_file or flow.name,
                    target_artifact=f"src/main/mule/flows/{self._safe_name(flow.name)}.xml",
                    dependencies=["global-config", "properties"],
                )
            )
        for subflow in project.subflows:
            tasks.append(
                MigrationTask(
                    id=f"subflow:{subflow.name}",
                    type="SUBFLOW_CONVERSION",
                    source=subflow.source_file or subflow.name,
                    target_artifact=f"src/main/mule/flows/{self._safe_name(subflow.name)}.xml",
                    dependencies=["global-config"],
                )
            )
        for transformation in project.transformations:
            task_type = "ESQL_CONVERSION" if transformation.esql_modules else "MAP_CONVERSION"
            tasks.append(
                MigrationTask(
                    id=f"transform:{transformation.name}",
                    type=task_type,
                    source=transformation.source_file or transformation.name,
                    target_artifact="src/main/resources/dwl/transformations.dwl",
                    dependencies=["scaffold"],
                )
            )
        for schema in project.schemas:
            tasks.append(
                MigrationTask(
                    id=f"schema:{schema.name}",
                    type="XSD_TO_RAML",
                    source=schema.source_file or schema.name,
                    target_artifact=f"src/main/resources/api/types/{schema.name}.raml",
                    dependencies=["scaffold"],
                )
            )
        for service in project.services:
            tasks.append(
                MigrationTask(
                    id=f"service:{service.name}",
                    type="WSDL_TO_APIKIT",
                    source=service.source_file or service.name,
                    target_artifact="src/main/resources/api/api.raml",
                    dependencies=["scaffold", *[f"schema:{schema.name}" for schema in project.schemas]],
                )
            )
        for asset in project.java_assets:
            source_name = asset.source_file.replace("\\", "/").split("/")[-1]
            tasks.append(
                MigrationTask(
                    id=f"java:{source_name}",
                    type="JAVA_COMPUTE_MIGRATION",
                    source=asset.source_file,
                    target_artifact="src/main/java",
                    dependencies=["scaffold", "pom"],
                )
            )
        tasks.append(
            MigrationTask(
                id="mule-project-assembly",
                type="MULE_PROJECT_ASSEMBLY",
                source=project.project_path,
                target_artifact="pom.xml",
                dependencies=[task.id or task.task_id for task in tasks],
            )
        )
        return tasks

    def _safe_name(self, name: str) -> str:
        return re.sub(r"[^a-zA-Z0-9_\-]", "_", str(name)) or "flow"
