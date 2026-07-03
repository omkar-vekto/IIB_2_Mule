"""Enterprise CLI for IIB/ACE to Mule 4 migration accelerator.

Uses Click directly for compatibility with Click 8.3+.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import click

from cli.utils.utils import prepared_source

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

def _get_console():
    try:
        from rich.console import Console
        return Console()
    except ImportError:
        return None


@click.group()
@click.version_option(version="1.0.0")
def app():
    """IIB/ACE to Mule 4 Enterprise Migration Accelerator.

    Migrates IBM Integration Bus (IIB) / App Connect Enterprise (ACE)
    projects to MuleSoft Mule 4.
    """


@app.command()
@click.option(
    "--source",
    "-s",
    "--input",
    "-i",
    "source",
    required=True,
    type=click.Path(exists=True, path_type=Path),
    help="IIB/ACE project directory or archive (.zip/.bar/.appzip/.libzip/.ear/.war/.par/.tar/.tgz)",
)
@click.option("--output", "-o", default=None, type=click.Path(path_type=Path), help="Output analysis JSON file")
@click.option("--api-key", default=None, help="Optional LLM API key for this run")
@click.option("--model", default=None, help="Optional LLM model name for this run")
@click.option("--provider", default=None, help="Optional LLM provider: gemini, openai, anthropic/claude")
@click.option("--verbose", is_flag=True, default=False, help="Enable verbose output")
def analyze(source: Path, output: Path | None, api_key: str | None, model: str | None, provider: str | None, verbose: bool) -> None:
    """Analyze an IIB/ACE project and produce a migration analysis report."""
    from migration.iib.ir.iib_ir_builder import IIBIRBuilder
    from migration.iib.knowledge.loader import KnowledgeLoader

    _apply_llm_options(api_key=api_key, model=model, provider=provider)
    click.echo(f"Analyzing: {source}")
    try:
        builder = IIBIRBuilder()
        with prepared_source(source) as prepared:
            ir = builder.build(prepared)
    except Exception as exc:
        click.echo(f"ERROR: {exc}", err=True)
        raise SystemExit(1) from exc

    kb = KnowledgeLoader()
    nodes_by_kind: dict[str, int] = {}
    for flow in [*ir.flows, *ir.subflows]:
        for node in flow.nodes:
            nodes_by_kind[node.kind.value] = nodes_by_kind.get(node.kind.value, 0) + 1

    total_nodes = sum(nodes_by_kind.values())
    auto_nodes = sum(count for kind, count in nodes_by_kind.items() if kb.is_automatable(kind))
    automation_pct = round(auto_nodes / total_nodes * 100, 1) if total_nodes else 0

    manual_items: list[str] = []
    for asset in ir.java_assets:
        if getattr(asset, "uses_mb_api", False):
            manual_items.append(f"JavaCompute with IBM broker API: {Path(asset.source_file).name}")

    analysis = {
        "sourceProject": str(source),
        "applications": 1,
        "flows": len(ir.flows),
        "subflows": len(ir.subflows),
        "esqlModules": sum(len(t.esql_modules) for t in ir.transformations),
        "transformations": len(ir.transformations),
        "schemas": len(ir.schemas),
        "services": len(ir.services),
        "connectors": len(ir.connectors),
        "javaAssets": len(ir.java_assets),
        "nodesByKind": nodes_by_kind,
        "totalNodes": total_nodes,
        "automationPercentage": automation_pct,
        "manualEffort": f"{round(100 - automation_pct, 1)}%",
        "manualRemediationItems": manual_items,
        "complexityScore": _complexity_score(ir),
        "sourceFiles": len(ir.source_files),
    }

    output_path = output or source.parent / "migration-analysis.json"
    output_path.write_text(json.dumps(analysis, indent=2, default=str), encoding="utf-8")
    click.echo(f"Analysis written to: {output_path}")
    click.echo(f"Flows: {analysis['flows']} | Subflows: {analysis['subflows']} | Automation: {automation_pct}%")
    if verbose:
        click.echo(json.dumps(analysis, indent=2, default=str))


@app.command()
@click.option(
    "--source",
    "-s",
    "--input",
    "-i",
    "source",
    required=True,
    type=click.Path(exists=True, path_type=Path),
    help="IIB/ACE project directory or archive (.zip/.bar/.appzip/.libzip/.ear/.war/.par/.tar/.tgz)",
)
@click.option(
    "--target",
    "-t",
    "--output",
    "-o",
    "target",
    required=True,
    type=click.Path(path_type=Path),
    help="Mule 4 output directory",
)
@click.option("--verbose", is_flag=True, default=False, help="Enable verbose output")
@click.option("--dry-run", is_flag=True, default=False, help="Analyze only, do not write files")
@click.option("--api-key", default=None, help="Optional LLM API key for this run")
@click.option("--model", default=None, help="Optional LLM model name for this run")
@click.option("--provider", default=None, help="Optional LLM provider: gemini, openai, anthropic/claude")
def migrate(
    source: Path,
    target: Path,
    verbose: bool,
    dry_run: bool,
    api_key: str | None,
    model: str | None,
    provider: str | None,
) -> None:
    """Migrate an IIB/ACE project to Mule 4."""
    import logging
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, format="%(message)s", force=True)

    _apply_llm_options(api_key=api_key, model=model, provider=provider)
    click.echo(f"Migrating: {source} -> {target}")
    if dry_run:
        click.echo("[DRY RUN] No files will be written.")

    try:
        with prepared_source(source) as prepared:
            result = asyncio.run(_run_migration(prepared, target))
    except Exception as exc:
        click.echo(f"ERROR: {exc}", err=True)
        if verbose:
            import traceback
            traceback.print_exc()
        raise SystemExit(1) from exc

    status = result["status"]
    click.echo(f"Status: {status}")
    click.echo(f"Generated: {len(result['generatedFiles'])} files in {result['outputPath']}")
    if result["errors"]:
        click.echo(f"Warnings: {len(result['errors'])} validation issue(s)")
        for err in result["errors"][:5]:
            click.echo(f"  - {err.get('artifact', '?')}: {err.get('message', '?')}")


@app.command()
@click.option("--project", "-p", required=True, type=click.Path(exists=True, path_type=Path), help="Generated Mule 4 project path")
@click.option("--maven", is_flag=True, default=False, help="Run mvn clean compile")
def validate(project: Path, maven: bool) -> None:
    """Validate a generated Mule 4 project."""
    from migration.iib.agents.validator_agent import ValidatorAgent
    from migration.iib.ir.iib_ir_models import MigrationProject

    click.echo(f"Validating: {project}")
    dummy_ir = MigrationProject.empty(project)
    generated_files: dict[str, str] = {}
    for path in project.rglob("*"):
        if path.is_file() and path.suffix.lower() in {".xml", ".yaml", ".yml", ".raml", ".dwl", ".json"}:
            relative = str(path.relative_to(project)).replace("\\", "/")
            try:
                generated_files[relative] = path.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                pass

    validator = ValidatorAgent()
    errors = validator.validate(generated_files, dummy_ir, project if maven else None)

    if not errors:
        click.echo("Validation passed with no errors.")
    else:
        click.echo(f"Found {len(errors)} issue(s):")
        for err in errors:
            click.echo(f"  [{err.severity}] {err.artifact}: {err.message}")
        raise SystemExit(1)


@app.command()
@click.option("--project", "-p", required=True, type=click.Path(path_type=Path), help="Mule 4 project or analysis JSON path")
@click.option("--output", "-o", default=None, type=click.Path(path_type=Path), help="HTML report output path")
@click.option("--migration-id", default="", help="Optional migration ID tag")
def report(project: Path, output: Path | None, migration_id: str) -> None:
    """Generate an HTML migration report."""
    from migration.iib.generators.report_generator import MigrationReportGenerator

    analysis_file = project if project.suffix == ".json" else project.parent / "migration-analysis.json"
    analysis_data: dict = {}
    if analysis_file.exists():
        analysis_data = json.loads(analysis_file.read_text(encoding="utf-8"))

    base_dir = project.parent if project.suffix == ".json" else project
    output_path = output or base_dir / "migration-report.html"
    generator = MigrationReportGenerator()
    html = generator.generate(analysis_data, migration_id=migration_id, project_path=str(project))
    output_path.write_text(html, encoding="utf-8")
    click.echo(f"Report written to: {output_path}")


@app.command()
def doctor() -> None:
    """Check environment, dependencies, and configuration health."""
    click.echo("=== Environment Health Check ===")
    checks: list[tuple[str, bool, str]] = []

    try:
        import litellm  # noqa: F401
        checks.append(("LiteLLM", True, "installed"))
    except ImportError:
        checks.append(("LiteLLM", False, "not installed - LLM features disabled"))

    try:
        import langgraph  # noqa: F401
        checks.append(("LangGraph", True, "installed"))
    except ImportError:
        checks.append(("LangGraph", False, "not installed - deterministic fallback active"))

    import os
    gemini_key = os.getenv("GEMINI_API_KEY", "")
    checks.append(("GEMINI_API_KEY", bool(gemini_key and not gemini_key.startswith("replace-")), "configured" if gemini_key else "not set"))

    import shutil
    mvn = shutil.which("mvn") or shutil.which("mvn.cmd")
    checks.append(("Maven", bool(mvn), f"found at {mvn}" if mvn else "not found"))

    for name, ok, detail in checks:
        status = "OK" if ok else "WARN"
        click.echo(f"  [{status}] {name}: {detail}")


@app.command()
def version() -> None:
    """Show version information."""
    click.echo("iib-mule-migrator v1.0.0")
    click.echo("Enterprise IIB/ACE to Mule 4 Migration Accelerator")
    click.echo("Supports: IIB v9/v10, ACE v11/v12/v13 to Mule 4.x")


def _apply_llm_options(api_key: str | None = None, model: str | None = None, provider: str | None = None) -> None:
    normalized_provider = (provider or _infer_provider_from_model(model) or os.getenv("LLM_PROVIDER") or "gemini").lower()
    if normalized_provider == "claude":
        normalized_provider = "anthropic"

    if provider:
        os.environ["LLM_PROVIDER"] = normalized_provider
    if model:
        os.environ["LLM_MODEL"] = model
        model_env = {
            "gemini": "GEMINI_MODEL",
            "openai": "OPENAI_MODEL",
            "anthropic": "ANTHROPIC_MODEL",
        }.get(normalized_provider)
        if model_env:
            os.environ[model_env] = model
    if api_key:
        key_env = {
            "gemini": "GEMINI_API_KEY",
            "openai": "OPENAI_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
        }.get(normalized_provider, "GEMINI_API_KEY")
        os.environ[key_env] = api_key


def _infer_provider_from_model(model: str | None) -> str | None:
    if not model:
        return None
    lowered = model.lower()
    if lowered.startswith("gemini") or lowered.startswith("gemini/"):
        return "gemini"
    if lowered.startswith("gpt") or lowered.startswith("openai/"):
        return "openai"
    if lowered.startswith("claude") or lowered.startswith("anthropic/"):
        return "anthropic"
    return None


async def _run_migration(source: Path, target: Path) -> dict:
    import logging

    from migration.iib.ir.iib_ir_builder import IIBIRBuilder
    from migration.iib.workflow.migration_graph import MigrationWorkflow
    from migration.iib.workflow.migration_state import create_initial_state

    logger = logging.getLogger(__name__)
    logger.info("[parse] Reading IIB/ACE source: %s", source)
    builder = IIBIRBuilder()
    ir = builder.build(source)
    logger.info(
        "[parse] Parsed %s flow(s), %s subflow(s), %s transformation(s), %s schema(s), %s service(s), %s source file(s)",
        len(ir.flows),
        len(ir.subflows),
        len(ir.transformations),
        len(ir.schemas),
        len(ir.services),
        len(ir.source_files),
    )
    workflow = MigrationWorkflow()
    state = create_initial_state(source, target, ir)
    final_state = await workflow.run(state)
    return {
        "status": final_state.status,
        "outputPath": str(target),
        "generatedFiles": sorted(final_state.generated_files.keys()),
        "errors": [err.model_dump() for err in final_state.errors],
        "metrics": final_state.metrics,
        "completedTasks": final_state.completed_tasks,
    }


def _complexity_score(ir) -> str:
    score = (len(ir.flows) * 2 + len(ir.subflows) + len(ir.transformations) * 3
             + len(ir.services) * 5 + len(ir.java_assets) * 4)
    if score < 20:
        return "LOW"
    if score < 100:
        return "MEDIUM"
    if score < 500:
        return "HIGH"
    return "VERY HIGH"


if __name__ == "__main__":
    app()
