from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api import app


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    app.state.runs_dir = tmp_path / "runs"
    with TestClient(app) as test_client:
        yield test_client


def _create_run(client: TestClient) -> str:
    response = client.post(
        "/api/runs",
        json={
            "users": 140,
            "transactions": 1200,
            "rings": 2,
            "ring_size": 5,
            "fraud_intensity": 0.85,
            "seed": 123,
        },
    )
    assert response.status_code == 201
    return response.json()["run_id"]


def test_create_run_writes_isolated_db(client: TestClient) -> None:
    run_id = _create_run(client)
    db_path = app.state.runs_dir / f"{run_id}.db"

    assert db_path.exists()
    summary_response = client.get(f"/api/runs/{run_id}/summary")
    assert summary_response.status_code == 200
    payload = summary_response.json()
    assert payload["dataset"]["users"] == 140
    assert payload["dataset"]["transactions"] == 1200
    assert payload["dataset"]["rings"] == 2
    assert payload["analysis"] is None


def test_create_run_rejects_invalid_parameters(client: TestClient) -> None:
    response = client.post(
        "/api/runs",
        json={
            "users": 50,
            "transactions": 30,
            "rings": 1,
            "ring_size": 5,
            "fraud_intensity": 0.5,
            "seed": 1,
        },
    )

    assert response.status_code == 422


def test_analysis_fails_clearly_before_generation(client: TestClient) -> None:
    response = client.post(
        "/api/runs/missing-run/analysis",
        json={
            "threshold": 0.55,
            "alpha": 0.35,
            "beta": 0.25,
            "gamma": 0.25,
            "delta": 0.15,
            "min_cluster_size": 3,
        },
    )

    assert response.status_code == 404
    assert "Unknown run" in response.json()["detail"]


def test_graph_endpoint_respects_focused_max_node_limit(client: TestClient) -> None:
    run_id = _create_run(client)
    analysis_response = client.post(
        f"/api/runs/{run_id}/analysis",
        json={
            "threshold": 0.52,
            "alpha": 0.35,
            "beta": 0.25,
            "gamma": 0.25,
            "delta": 0.15,
            "min_cluster_size": 3,
        },
    )
    assert analysis_response.status_code == 200
    assert analysis_response.json()["summary"]["suspicious_clusters"] >= 1

    graph_response = client.get(f"/api/runs/{run_id}/graph?max_nodes=35")
    assert graph_response.status_code == 200
    payload = graph_response.json()
    assert 0 < len(payload["nodes"]) <= 35
    assert len(payload["edges"]) > 0
    assert payload["focus"]["max_nodes"] == 35
