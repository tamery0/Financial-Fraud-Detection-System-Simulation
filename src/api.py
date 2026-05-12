"""FastAPI entrypoint for the fraud graph web simulation."""

from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from src import config
from src.web import (
    AnalysisRunRequest,
    AnalysisRunResponse,
    ClusterSummary,
    GraphPayload,
    RunCreateRequest,
    RunCreateResponse,
    RunSummaryResponse,
    analyze_run,
    create_run,
    get_clusters_for_run,
    get_run_summary,
    graph_payload,
)


app = FastAPI(
    title="Fraud Graph Simulation API",
    version="1.0.0",
    description="Interactive API for synthetic financial fraud graph simulations.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def runs_dir(request: Request) -> Path:
    return Path(getattr(request.app.state, "runs_dir", config.DEFAULT_RUNS_DIR))


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/runs", response_model=RunCreateResponse, status_code=201)
def post_run(
    payload: RunCreateRequest,
    run_dir: Path = Depends(runs_dir),
) -> RunCreateResponse:
    try:
        return create_run(payload, runs_dir=run_dir)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/runs/{run_id}/analysis", response_model=AnalysisRunResponse)
def post_analysis(
    run_id: str,
    payload: AnalysisRunRequest,
    run_dir: Path = Depends(runs_dir),
) -> AnalysisRunResponse:
    try:
        return analyze_run(run_id, payload, runs_dir=run_dir)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/runs/{run_id}/summary", response_model=RunSummaryResponse)
def get_summary(
    run_id: str,
    run_dir: Path = Depends(runs_dir),
) -> RunSummaryResponse:
    try:
        return get_run_summary(run_id, runs_dir=run_dir)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/runs/{run_id}/clusters", response_model=list[ClusterSummary])
def get_clusters(
    run_id: str,
    run_dir: Path = Depends(runs_dir),
    limit: int = Query(default=100, ge=1, le=500),
    min_score: float = Query(default=0.0, ge=0.0, le=1.0),
    suspicious_only: bool = Query(default=False),
) -> list[ClusterSummary]:
    try:
        return get_clusters_for_run(
            run_id,
            runs_dir=run_dir,
            limit=limit,
            min_score=min_score,
            suspicious_only=suspicious_only,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/runs/{run_id}/graph", response_model=GraphPayload)
def get_graph(
    run_id: str,
    run_dir: Path = Depends(runs_dir),
    max_nodes: int = Query(default=220, ge=10, le=450),
    min_score: float = Query(default=0.0, ge=0.0, le=1.0),
    suspicious_only: bool = Query(default=False),
    cluster_id: str | None = Query(default=None),
    node_id: str | None = Query(default=None),
    expand_neighbors: bool = Query(default=True),
) -> GraphPayload:
    try:
        return graph_payload(
            run_id,
            runs_dir=run_dir,
            max_nodes=max_nodes,
            min_score=min_score,
            suspicious_only=suspicious_only,
            cluster_id=cluster_id,
            node_id=node_id,
            expand_neighbors=expand_neighbors,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


_frontend_dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if _frontend_dist.exists():
    app.mount("/", StaticFiles(directory=_frontend_dist, html=True), name="frontend")
