from __future__ import annotations

import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from main import migrate

app = FastAPI(title="IIB/ACE to Mule 4 Migration Accelerator", version="1.0.0")


class MigrationRequest(BaseModel):
    inputPath: str
    outputPath: str


class MigrationResponse(BaseModel):
    status: str
    outputPath: str
    generatedFiles: list[str]
    errors: list[dict]


@app.post("/migration/iib-to-mule", response_model=MigrationResponse)
async def iib_to_mule(request: MigrationRequest) -> MigrationResponse:
    input_path = Path(request.inputPath)
    output_path = Path(request.outputPath)
    if not input_path.exists():
        raise HTTPException(status_code=400, detail=f"Input path does not exist: {input_path}")
    try:
        result = await migrate(input_path, output_path)
        return MigrationResponse(**result)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
