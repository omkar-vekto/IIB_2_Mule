from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from migration.iib.ir.iib_ir_builder import IIBIRBuilder
from migration.iib.workflow.migration_graph import MigrationWorkflow
from migration.iib.workflow.migration_state import create_initial_state


def configure_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )


async def migrate(input_path: Path, output_path: Path) -> dict:
    builder = IIBIRBuilder()
    project_ir = builder.build(input_path)
    workflow = MigrationWorkflow()
    state = create_initial_state(input_path, output_path, project_ir)
    final_state = await workflow.run(state)
    if final_state.errors:
        logging.warning("Migration completed with %s validation issue(s)", len(final_state.errors))
    return {
        "status": final_state.status,
        "outputPath": str(output_path),
        "generatedFiles": sorted(final_state.generated_files.keys()),
        "errors": [error.model_dump() for error in final_state.errors],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="IIB/ACE to Mule 4 migration accelerator")
    subparsers = parser.add_subparsers(dest="command", required=True)
    migrate_parser = subparsers.add_parser("migrate", help="Migrate an IIB/ACE project to Mule 4")
    migrate_parser.add_argument("--input", required=True, dest="input_path", help="IIB/ACE project path")
    migrate_parser.add_argument("--output", required=True, dest="output_path", help="Mule project output path")
    migrate_parser.add_argument("--verbose", action="store_true", help="Enable debug logging")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    configure_logging(args.verbose)
    if args.command == "migrate":
        result = asyncio.run(migrate(Path(args.input_path), Path(args.output_path)))
        logging.info("Migration status: %s", result["status"])
        logging.info("Generated %s file(s) in %s", len(result["generatedFiles"]), result["outputPath"])


if __name__ == "__main__":
    main()
