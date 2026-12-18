from __future__ import annotations

import os
from typing import List

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .agents import ArbiterSwarm
from .evals import run_benchmark_suite
from .models import ContractInput, DealRun, HITLDecisionRequest

app = FastAPI(
    title="ARBITER — Multi-Agent Deal-Desk & Contract-to-ERP Swarm",
    version="1.0.0",
)

swarm = ArbiterSwarm()
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "arbiter-deal-desk"}


@app.post("/api/deals/process", response_model=DealRun)
def process_deal(inp: ContractInput) -> DealRun:
    return swarm.process_deal(inp)


@app.get("/api/deals", response_model=List[DealRun])
def list_deals(limit: int = 20) -> List[DealRun]:
    return swarm.store.list_runs(limit=limit)


@app.post("/api/deals/{run_id}/approve", response_model=DealRun)
def approve_deal(run_id: str, body: HITLDecisionRequest) -> DealRun:
    res = swarm.resolve_hitl(run_id, approve=True, reviewer_note=body.reviewer_note)
    if not res:
        raise HTTPException(status_code=404, detail="Deal run not found.")
    return res


@app.post("/api/deals/{run_id}/reject", response_model=DealRun)
def reject_deal(run_id: str, body: HITLDecisionRequest) -> DealRun:
    res = swarm.resolve_hitl(run_id, approve=False, reviewer_note=body.reviewer_note)
    if not res:
        raise HTTPException(status_code=404, detail="Deal run not found.")
    return res


@app.post("/api/evals/run")
def run_evals() -> dict:
    return run_benchmark_suite()
