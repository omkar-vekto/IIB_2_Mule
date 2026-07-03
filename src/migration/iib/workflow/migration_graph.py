from __future__ import annotations

import logging
import asyncio
import time
from pathlib import Path
from typing import Any

from migration.iib.ir.iib_ir_models import MigrationTask, TaskStatus
from migration.iib.agents.designer_agent import DesignerAgent
from migration.iib.agents.fixer_agent import FixerAgent
from migration.iib.agents.generator_agent import GeneratorAgent
from migration.iib.agents.planner_agent import PlannerAgent
from migration.iib.agents.validator_agent import ValidatorAgent
from migration.iib.workflow.migration_state import MigrationState

logger = logging.getLogger(__name__)


class MigrationWorkflow:
    def __init__(self) -> None:
        self.planner = PlannerAgent()
        self.designer = DesignerAgent()
        self.generator = GeneratorAgent()
        self.validator = ValidatorAgent()
        self.fixer = FixerAgent()
        self.graph = self._build_graph()

    async def run(self, state: MigrationState) -> MigrationState:
        logger.info("[1/6] Planning migration tasks")
        if self.graph is None:
            return await self._run_without_langgraph(state)
        result = await self.graph.ainvoke(state)
        return result if isinstance(result, MigrationState) else MigrationState.model_validate(result)

    def _build_graph(self) -> Any | None:
        try:
            from langgraph.graph import END, START, StateGraph
        except Exception:  # pragma: no cover - exercised when dependency is absent
            logger.warning("LangGraph is not installed; using deterministic local workflow")
            return None

        graph = StateGraph(MigrationState)
        graph.add_node("planner_agent", self._planner_node)
        graph.add_node("designer_agent", self._designer_node)
        graph.add_node("task_executor", self._task_executor_node)
        graph.add_node("generator_agent", self._generator_node)
        graph.add_node("validator_agent", self._validator_node)
        graph.add_node("fixer_agent", self._fixer_node)
        graph.add_node("complete_task", self._complete_node)
        graph.add_edge(START, "planner_agent")
        graph.add_edge("planner_agent", "designer_agent")
        graph.add_edge("designer_agent", "task_executor")
        graph.add_edge("task_executor", "generator_agent")
        graph.add_edge("generator_agent", "validator_agent")
        graph.add_conditional_edges(
            "validator_agent",
            self._validation_route,
            {"success": "complete_task", "retry": "fixer_agent", "failed": "complete_task"},
        )
        graph.add_edge("fixer_agent", "validator_agent")
        graph.add_edge("complete_task", END)
        return graph.compile()

    async def _run_without_langgraph(self, state: MigrationState) -> MigrationState:
        state = await self._planner_node(state)
        state = await self._designer_node(state)
        state = await self._task_executor_node(state)
        state = await self._generator_node(state)
        while True:
            state = await self._validator_node(state)
            route = self._validation_route(state)
            if route == "retry":
                state = await self._fixer_node(state)
                continue
            return await self._complete_node(state)

    async def _planner_node(self, state: MigrationState) -> MigrationState:
        state.migration_tasks = self.planner.plan(state.ir)
        state.status = "planned"
        self._checkpoint(state, "planned")
        logger.info("[plan] Planned %s migration task(s)", len(state.migration_tasks))
        for index, task in enumerate(state.migration_tasks, start=1):
            logger.info(
                "[plan] %02d. %s -> %s (%s)",
                index,
                task.type,
                task.target_artifact or "n/a",
                task.id or task.task_id,
            )
        return state

    async def _designer_node(self, state: MigrationState) -> MigrationState:
        logger.info("[2/6] Designing Mule architecture")
        state.design = await self.designer.design(state.ir)
        state.status = "designed"
        self._checkpoint(state, "designed")
        logger.info("[design] Completed architecture design")
        return state

    async def _task_executor_node(self, state: MigrationState) -> MigrationState:
        logger.info("[3/6] Resolving task dependencies")
        start = time.time()
        batches = self._dependency_batches(state.migration_tasks)
        for batch_index, batch in enumerate(batches, start=1):
            logger.info(
                "[tasks] Batch %s/%s: %s task(s): %s",
                batch_index,
                len(batches),
                len(batch),
                ", ".join(task.id or task.task_id for task in batch),
            )
            for task in batch:
                task.status = TaskStatus.RUNNING
            results = await asyncio.gather(*(self._execute_task(task, state) for task in batch))
            for task, success in results:
                if success:
                    task.status = TaskStatus.COMPLETED
                    if task.id and task.id not in state.completed_tasks:
                        state.completed_tasks.append(task.id)
                    if task.target_artifact:
                        task.generated_outputs.append(task.target_artifact)
                else:
                    task.status = TaskStatus.FAILED
                    if task.id and task.id not in state.failed_tasks:
                        state.failed_tasks.append(task.id)
            state.metrics[f"batch_{batch_index}_size"] = len(batch)
        state.metrics["task_execution_seconds"] = round(time.time() - start, 3)
        state.task_report = [task.model_dump() for task in state.migration_tasks]
        state.status = "tasks_executed"
        self._checkpoint(state, "tasks_executed")
        logger.info("[tasks] Completed dependency execution in %.3fs", state.metrics["task_execution_seconds"])
        return state

    async def _generator_node(self, state: MigrationState) -> MigrationState:
        logger.info("[4/6] Generating Mule project artifacts")
        state.generated_files = await self.generator.generate(state.ir, Path(state.output_path), state.design)
        state.status = "generated"
        self._checkpoint(state, "generated")
        logger.info("[generate] Generated %s artifact(s)", len(state.generated_files))
        return state

    async def _validator_node(self, state: MigrationState) -> MigrationState:
        logger.info("[5/6] Validating generated Mule project")
        state.errors = self.validator.validate(state.generated_files, state.ir, Path(state.output_path))
        state.status = "validated" if not state.errors else "validation_failed"
        self._checkpoint(state, state.status)
        if state.errors:
            logger.info("[validate] Found %s issue(s)", len(state.errors))
            for error in state.errors[:10]:
                logger.info("[validate] - %s: %s", error.artifact, error.message)
        else:
            logger.info("[validate] Validation passed with no issues")
        return state

    async def _fixer_node(self, state: MigrationState) -> MigrationState:
        state.retry_count += 1
        logger.info("[fix] Attempt %s/%s for %s validation issue(s)", state.retry_count, state.max_retries, len(state.errors))
        state.generated_files = await self.fixer.fix(state.generated_files, state.errors, Path(state.output_path))
        state.status = "fixed"
        self._checkpoint(state, "fixed")
        logger.info("[fix] Fix attempt completed")
        return state

    async def _complete_node(self, state: MigrationState) -> MigrationState:
        logger.info("[6/6] Completing migration")
        state.status = "completed" if not state.errors else "completed_with_errors"
        self._checkpoint(state, state.status)
        logger.info("[complete] Migration status: %s", state.status)
        return state

    def _validation_route(self, state: MigrationState) -> str:
        if not state.errors:
            return "success"
        if state.retry_count < state.max_retries:
            return "retry"
        return "failed"

    async def _execute_task(self, task: MigrationTask, state: MigrationState) -> tuple[MigrationTask, bool]:
        for attempt in range(state.max_retries):
            try:
                task.retry_count = attempt
                await asyncio.sleep(0)
                return task, True
            except Exception as exc:
                task.metadata["last_error"] = str(exc)
        return task, False

    def _dependency_batches(self, tasks: list[MigrationTask]) -> list[list[MigrationTask]]:
        pending = {task.id or task.task_id: task for task in tasks}
        completed: set[str] = set()
        batches: list[list[MigrationTask]] = []
        while pending:
            ready = [
                task
                for task_id, task in pending.items()
                if all(dependency in completed or dependency not in pending for dependency in task.dependencies)
            ]
            if not ready:
                ready = list(pending.values())
            batches.append(ready)
            for task in ready:
                task_id = task.id or task.task_id
                completed.add(task_id)
                pending.pop(task_id, None)
        return batches

    def _checkpoint(self, state: MigrationState, label: str) -> None:
        checkpoint = {
            "label": label,
            "status": state.status,
            "retry_count": state.retry_count,
            "completed_tasks": len(state.completed_tasks),
            "failed_tasks": len(state.failed_tasks),
            "generated_files": len(state.generated_files),
            "errors": len(state.errors),
        }
        state.checkpoints.append(checkpoint)
        try:
            output = Path(state.output_path)
            output.mkdir(parents=True, exist_ok=True)
            checkpoint_dir = output / ".migration-checkpoints"
            checkpoint_dir.mkdir(parents=True, exist_ok=True)
            (checkpoint_dir / f"{len(state.checkpoints):03d}-{label}.json").write_text(
                state.model_dump_json(indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            logger.debug("Could not write checkpoint %s: %s", label, exc)
