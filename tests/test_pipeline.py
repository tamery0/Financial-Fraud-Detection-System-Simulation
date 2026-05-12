from __future__ import annotations

from pathlib import Path

import networkx as nx

from src.analysis import AnalysisParams, kosaraju_scc, run_analysis
from src.db import connect, insert_fraud_rings, insert_transactions, insert_users, reset_db
from src.synthetic import as_sql_rows, generate_synthetic_dataset


def test_kosaraju_known_graph() -> None:
    graph = nx.DiGraph()
    graph.add_edges_from(
        [
            ("A", "B"),
            ("B", "A"),
            ("B", "C"),
            ("C", "D"),
            ("D", "C"),
            ("D", "E"),
        ]
    )
    components = kosaraju_scc(graph)
    component_sets = {frozenset(component) for component in components}
    assert frozenset({"A", "B"}) in component_sets
    assert frozenset({"C", "D"}) in component_sets
    assert frozenset({"E"}) in component_sets


def test_synthetic_generation_is_deterministic() -> None:
    dataset_1 = generate_synthetic_dataset(
        n_users=200,
        n_transactions=1500,
        n_rings=2,
        ring_size=5,
        fraud_intensity=0.8,
        seed=123,
    )
    dataset_2 = generate_synthetic_dataset(
        n_users=200,
        n_transactions=1500,
        n_rings=2,
        ring_size=5,
        fraud_intensity=0.8,
        seed=123,
    )
    assert dataset_1.users == dataset_2.users
    assert dataset_1.transactions == dataset_2.transactions
    assert dataset_1.fraud_rings == dataset_2.fraud_rings


def test_end_to_end_pipeline_flags_seeded_ring(tmp_path: Path) -> None:
    db_path = tmp_path / "fraud_test.db"
    conn = connect(db_path)
    try:
        reset_db(conn)
        dataset = generate_synthetic_dataset(
            n_users=500,
            n_transactions=6000,
            n_rings=3,
            ring_size=6,
            fraud_intensity=0.9,
            seed=77,
        )
        users, txs, rings = as_sql_rows(dataset)
        insert_users(conn, users)
        insert_transactions(conn, txs)
        insert_fraud_rings(conn, rings)

        summary = run_analysis(
            conn,
            AnalysisParams(
                threshold=0.52,
                alpha=0.35,
                beta=0.25,
                gamma=0.25,
                delta=0.15,
                min_cluster_size=3,
            ),
        )
        assert summary.total_nodes == 500
        assert summary.total_edges > 0
        assert summary.suspicious_clusters >= 1

        suspicious_clusters = conn.execute(
            "SELECT cluster_id FROM analysis_clusters WHERE is_suspicious = 1;"
        ).fetchall()
        suspicious_member_map: dict[str, set[str]] = {}
        for row in suspicious_clusters:
            cluster_id = row["cluster_id"]
            members = conn.execute(
                "SELECT user_id FROM analysis_nodes WHERE cluster_id = ?;",
                (cluster_id,),
            ).fetchall()
            suspicious_member_map[cluster_id] = {m["user_id"] for m in members}

        ring_rows = conn.execute("SELECT ring_id, user_id FROM fraud_rings;").fetchall()
        rings_map: dict[str, set[str]] = {}
        for row in ring_rows:
            rings_map.setdefault(row["ring_id"], set()).add(row["user_id"])

        captured_count = 0
        for ring_members in rings_map.values():
            best_overlap = 0.0
            for members in suspicious_member_map.values():
                overlap = len(ring_members & members) / float(len(ring_members))
                best_overlap = max(best_overlap, overlap)
            if best_overlap >= 0.5:
                captured_count += 1

        assert captured_count >= 1
    finally:
        conn.close()

