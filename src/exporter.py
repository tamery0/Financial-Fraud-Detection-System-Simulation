"""Export analysis outputs to CSV and JSON files."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import sqlite3


def _write_csv(path: Path, rows: list[sqlite3.Row]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        if not rows:
            f.write("")
            return
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        for row in rows:
            writer.writerow(dict(row))


def export_node_metrics(conn: sqlite3.Connection, output_dir: str | Path) -> Path:
    output_path = Path(output_dir) / "node_metrics.csv"
    rows = conn.execute(
        """
        SELECT
            user_id, cluster_id, in_degree, out_degree, weighted_degree,
            in_tx_count, out_tx_count, total_amount_in, total_amount_out, is_seed_fraud
        FROM analysis_nodes
        ORDER BY weighted_degree DESC, user_id ASC;
        """
    ).fetchall()
    _write_csv(output_path, rows)
    return output_path


def export_scc_summary(conn: sqlite3.Connection, output_dir: str | Path) -> Path:
    output_path = Path(output_dir) / "scc_summary.csv"
    rows = conn.execute(
        """
        SELECT
            cluster_id, size, internal_edges, internal_tx_count, internal_volume,
            density, ext_in_edges, ext_out_edges, cycle_3_count, cycle_4_count,
            cycle_signal, external_openness, fraud_score, is_suspicious
        FROM analysis_clusters
        ORDER BY fraud_score DESC, size DESC, cluster_id ASC;
        """
    ).fetchall()
    _write_csv(output_path, rows)
    return output_path


def export_flagged_clusters(conn: sqlite3.Connection, output_dir: str | Path) -> Path:
    output_path = Path(output_dir) / "flagged_clusters.json"
    clusters = conn.execute(
        """
        SELECT
            cluster_id, size, internal_edges, internal_tx_count, internal_volume,
            density, ext_in_edges, ext_out_edges, cycle_3_count, cycle_4_count,
            cycle_signal, external_openness, fraud_score
        FROM analysis_clusters
        WHERE is_suspicious = 1
        ORDER BY fraud_score DESC, size DESC;
        """
    ).fetchall()

    payload: list[dict[str, object]] = []
    for cluster in clusters:
        cluster_id = cluster["cluster_id"]
        members = conn.execute(
            """
            SELECT user_id, weighted_degree, is_seed_fraud
            FROM analysis_nodes
            WHERE cluster_id = ?
            ORDER BY weighted_degree DESC, user_id ASC;
            """,
            (cluster_id,),
        ).fetchall()
        overlap = conn.execute(
            """
            SELECT fr.ring_id, COUNT(*) AS overlap_count
            FROM fraud_rings fr
            JOIN analysis_nodes an ON an.user_id = fr.user_id
            WHERE an.cluster_id = ?
            GROUP BY fr.ring_id
            ORDER BY overlap_count DESC;
            """,
            (cluster_id,),
        ).fetchall()
        item = dict(cluster)
        item["members"] = [dict(row) for row in members]
        item["ring_overlap"] = [dict(row) for row in overlap]
        payload.append(item)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    return output_path


def export_all(conn: sqlite3.Connection, output_dir: str | Path) -> list[Path]:
    return [
        export_node_metrics(conn, output_dir),
        export_scc_summary(conn, output_dir),
        export_flagged_clusters(conn, output_dir),
    ]

