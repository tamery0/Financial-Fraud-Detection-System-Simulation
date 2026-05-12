"""Web API models and services for interactive fraud graph simulations."""

from __future__ import annotations

import math
from pathlib import Path
import re
import sqlite3
import uuid
from typing import Any

from pydantic import BaseModel, Field

from src import config, db
from src.analysis import AnalysisParams, run_analysis
from src.synthetic import as_sql_rows, generate_synthetic_dataset


RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{4,64}$")


class RunCreateRequest(BaseModel):
    users: int = Field(default=config.DEFAULT_USERS, ge=10, le=50_000)
    transactions: int = Field(default=config.DEFAULT_TRANSACTIONS, ge=10, le=500_000)
    rings: int = Field(default=config.DEFAULT_RINGS, ge=0, le=2_000)
    ring_size: int = Field(default=config.DEFAULT_RING_SIZE, ge=3, le=2_000)
    fraud_intensity: float = Field(default=config.DEFAULT_FRAUD_INTENSITY, ge=0.0, le=1.0)
    seed: int = Field(default=config.DEFAULT_SEED, ge=0)
    base_timestamp: str = Field(default="2026-01-01T00:00:00")


class AnalysisRunRequest(BaseModel):
    threshold: float = Field(default=config.DEFAULT_SCORE_THRESHOLD, ge=0.0, le=1.0)
    alpha: float = Field(default=config.DEFAULT_ALPHA, ge=0.0, le=1.0)
    beta: float = Field(default=config.DEFAULT_BETA, ge=0.0, le=1.0)
    gamma: float = Field(default=config.DEFAULT_GAMMA, ge=0.0, le=1.0)
    delta: float = Field(default=config.DEFAULT_DELTA, ge=0.0, le=1.0)
    min_cluster_size: int = Field(default=config.DEFAULT_MIN_CLUSTER_SIZE, ge=1, le=100_000)


class DatasetSummary(BaseModel):
    users: int
    transactions: int
    rings: int
    ring_memberships: int
    seed_fraud_users: int
    total_amount: float
    first_ts: str | None
    last_ts: str | None


class AnalysisRunSummary(BaseModel):
    total_clusters: int
    suspicious_clusters: int
    total_nodes: int
    total_edges: int
    top_score: float
    average_score: float


class RingOverlap(BaseModel):
    ring_id: str
    count: int


class ClusterSummary(BaseModel):
    cluster_id: str
    size: int
    internal_edges: int
    internal_tx_count: int
    internal_volume: float
    density: float
    ext_in_edges: int
    ext_out_edges: int
    cycle_3_count: int
    cycle_4_count: int
    cycle_signal: float
    external_openness: float
    fraud_score: float
    is_suspicious: bool
    ring_overlap: list[RingOverlap] = Field(default_factory=list)


class RunCreateResponse(BaseModel):
    run_id: str
    db_path: str
    dataset: DatasetSummary


class AnalysisRunResponse(BaseModel):
    run_id: str
    summary: AnalysisRunSummary
    clusters: list[ClusterSummary]


class RunSummaryResponse(BaseModel):
    run_id: str
    db_path: str
    dataset: DatasetSummary
    analysis: AnalysisRunSummary | None


class GraphNode(BaseModel):
    id: str
    label: str
    cluster_id: str
    segment: str
    in_degree: int
    out_degree: int
    weighted_degree: int
    in_tx_count: int
    out_tx_count: int
    total_amount_in: float
    total_amount_out: float
    is_seed_fraud: bool
    is_suspicious: bool
    fraud_score: float
    cluster_size: int
    size: float
    color: str
    show_label: bool


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    tx_count: int
    total_amount: float
    avg_amount: float
    is_suspicious_internal: bool
    size: float
    color: str


class GraphPayload(BaseModel):
    run_id: str
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    clusters: list[ClusterSummary]
    focus: dict[str, Any]


def create_run_id() -> str:
    return f"run_{uuid.uuid4().hex[:12]}"


def run_db_path(runs_dir: str | Path, run_id: str) -> Path:
    if not RUN_ID_PATTERN.fullmatch(run_id):
        raise FileNotFoundError(f"Unknown run: {run_id}")
    return Path(runs_dir) / f"{run_id}.db"


def _connect_existing(runs_dir: str | Path, run_id: str) -> sqlite3.Connection:
    path = run_db_path(runs_dir, run_id)
    if not path.exists():
        raise FileNotFoundError(f"Unknown run: {run_id}")
    return db.connect(path)


def _count(conn: sqlite3.Connection, sql: str, params: tuple[object, ...] = ()) -> int:
    row = conn.execute(sql, params).fetchone()
    if row is None:
        return 0
    return int(row[0])


def _has_analysis(conn: sqlite3.Connection) -> bool:
    return _count(conn, "SELECT COUNT(*) FROM analysis_clusters;") > 0


def dataset_summary(conn: sqlite3.Connection) -> DatasetSummary:
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS transactions,
            COALESCE(SUM(amount), 0.0) AS total_amount,
            MIN(ts) AS first_ts,
            MAX(ts) AS last_ts
        FROM transactions;
        """
    ).fetchone()
    return DatasetSummary(
        users=_count(conn, "SELECT COUNT(*) FROM users;"),
        transactions=int(row["transactions"]),
        rings=_count(conn, "SELECT COUNT(DISTINCT ring_id) FROM fraud_rings;"),
        ring_memberships=_count(conn, "SELECT COUNT(*) FROM fraud_rings;"),
        seed_fraud_users=_count(conn, "SELECT COUNT(*) FROM users WHERE is_seed_fraud = 1;"),
        total_amount=round(float(row["total_amount"]), 2),
        first_ts=row["first_ts"],
        last_ts=row["last_ts"],
    )


def analysis_summary(conn: sqlite3.Connection) -> AnalysisRunSummary | None:
    if not _has_analysis(conn):
        return None
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS total_clusters,
            COALESCE(SUM(is_suspicious), 0) AS suspicious_clusters,
            COALESCE(MAX(fraud_score), 0.0) AS top_score,
            COALESCE(AVG(fraud_score), 0.0) AS average_score
        FROM analysis_clusters;
        """
    ).fetchone()
    return AnalysisRunSummary(
        total_clusters=int(row["total_clusters"]),
        suspicious_clusters=int(row["suspicious_clusters"]),
        total_nodes=_count(conn, "SELECT COUNT(*) FROM users;"),
        total_edges=_count(conn, "SELECT COUNT(*) FROM v_edge_agg;"),
        top_score=round(float(row["top_score"]), 6),
        average_score=round(float(row["average_score"]), 6),
    )


def create_run(payload: RunCreateRequest, runs_dir: str | Path = config.DEFAULT_RUNS_DIR) -> RunCreateResponse:
    if payload.transactions < payload.users:
        raise ValueError("transactions must be greater than or equal to users")
    if payload.rings > 0 and payload.ring_size > payload.users:
        raise ValueError("ring_size cannot be greater than users")

    run_id = create_run_id()
    path = run_db_path(runs_dir, run_id)
    path.parent.mkdir(parents=True, exist_ok=True)

    conn = db.connect(path)
    try:
        db.reset_db(conn)
        dataset = generate_synthetic_dataset(
            n_users=payload.users,
            n_transactions=payload.transactions,
            n_rings=payload.rings,
            ring_size=payload.ring_size,
            fraud_intensity=payload.fraud_intensity,
            seed=payload.seed,
            base_timestamp=payload.base_timestamp,
        )
        users, txs, rings = as_sql_rows(dataset)
        db.insert_users(conn, users)
        db.insert_transactions(conn, txs)
        db.insert_fraud_rings(conn, rings)
        return RunCreateResponse(
            run_id=run_id,
            db_path=str(path),
            dataset=dataset_summary(conn),
        )
    finally:
        conn.close()


def analyze_run(
    run_id: str,
    payload: AnalysisRunRequest,
    runs_dir: str | Path = config.DEFAULT_RUNS_DIR,
) -> AnalysisRunResponse:
    conn = _connect_existing(runs_dir, run_id)
    try:
        if _count(conn, "SELECT COUNT(*) FROM users;") == 0:
            raise RuntimeError("Run has no generated source data")
        summary = run_analysis(
            conn,
            AnalysisParams(
                threshold=payload.threshold,
                alpha=payload.alpha,
                beta=payload.beta,
                gamma=payload.gamma,
                delta=payload.delta,
                min_cluster_size=payload.min_cluster_size,
            ),
        )
        db_summary = analysis_summary(conn)
        if db_summary is None:
            db_summary = AnalysisRunSummary(
                total_clusters=summary.total_clusters,
                suspicious_clusters=summary.suspicious_clusters,
                total_nodes=summary.total_nodes,
                total_edges=summary.total_edges,
                top_score=0.0,
                average_score=0.0,
            )
        return AnalysisRunResponse(
            run_id=run_id,
            summary=db_summary,
            clusters=cluster_summaries(conn, limit=25),
        )
    finally:
        conn.close()


def get_run_summary(
    run_id: str,
    runs_dir: str | Path = config.DEFAULT_RUNS_DIR,
) -> RunSummaryResponse:
    path = run_db_path(runs_dir, run_id)
    conn = _connect_existing(runs_dir, run_id)
    try:
        return RunSummaryResponse(
            run_id=run_id,
            db_path=str(path),
            dataset=dataset_summary(conn),
            analysis=analysis_summary(conn),
        )
    finally:
        conn.close()


def _ring_overlaps(
    conn: sqlite3.Connection,
    cluster_ids: list[str],
) -> dict[str, list[RingOverlap]]:
    if not cluster_ids:
        return {}
    placeholders = ",".join("?" for _ in cluster_ids)
    rows = conn.execute(
        f"""
        SELECT an.cluster_id, fr.ring_id, COUNT(*) AS overlap_count
        FROM analysis_nodes an
        JOIN fraud_rings fr ON fr.user_id = an.user_id
        WHERE an.cluster_id IN ({placeholders})
        GROUP BY an.cluster_id, fr.ring_id
        ORDER BY an.cluster_id ASC, overlap_count DESC, fr.ring_id ASC;
        """,
        cluster_ids,
    ).fetchall()
    output: dict[str, list[RingOverlap]] = {cluster_id: [] for cluster_id in cluster_ids}
    for row in rows:
        output[row["cluster_id"]].append(
            RingOverlap(ring_id=row["ring_id"], count=int(row["overlap_count"]))
        )
    return output


def _cluster_summaries_from_rows(
    conn: sqlite3.Connection,
    rows: list[sqlite3.Row],
) -> list[ClusterSummary]:
    cluster_ids = [row["cluster_id"] for row in rows]
    overlaps = _ring_overlaps(conn, cluster_ids)
    return [
        ClusterSummary(
            cluster_id=row["cluster_id"],
            size=int(row["size"]),
            internal_edges=int(row["internal_edges"]),
            internal_tx_count=int(row["internal_tx_count"]),
            internal_volume=float(row["internal_volume"]),
            density=float(row["density"]),
            ext_in_edges=int(row["ext_in_edges"]),
            ext_out_edges=int(row["ext_out_edges"]),
            cycle_3_count=int(row["cycle_3_count"]),
            cycle_4_count=int(row["cycle_4_count"]),
            cycle_signal=float(row["cycle_signal"]),
            external_openness=float(row["external_openness"]),
            fraud_score=float(row["fraud_score"]),
            is_suspicious=bool(row["is_suspicious"]),
            ring_overlap=overlaps.get(row["cluster_id"], []),
        )
        for row in rows
    ]


def cluster_summaries(
    conn: sqlite3.Connection,
    limit: int = 100,
    min_score: float = 0.0,
    suspicious_only: bool = False,
) -> list[ClusterSummary]:
    if not _has_analysis(conn):
        raise RuntimeError("Analysis has not been run for this run")

    filters = ["fraud_score >= ?"]
    params: list[object] = [min_score]
    if suspicious_only:
        filters.append("is_suspicious = 1")
    rows = conn.execute(
        f"""
        SELECT
            cluster_id, size, internal_edges, internal_tx_count, internal_volume,
            density, ext_in_edges, ext_out_edges, cycle_3_count, cycle_4_count,
            cycle_signal, external_openness, fraud_score, is_suspicious
        FROM analysis_clusters
        WHERE {" AND ".join(filters)}
        ORDER BY is_suspicious DESC, fraud_score DESC, size DESC, cluster_id ASC
        LIMIT ?;
        """,
        params + [limit],
    ).fetchall()
    return _cluster_summaries_from_rows(conn, rows)


def get_clusters_for_run(
    run_id: str,
    runs_dir: str | Path = config.DEFAULT_RUNS_DIR,
    limit: int = 100,
    min_score: float = 0.0,
    suspicious_only: bool = False,
) -> list[ClusterSummary]:
    conn = _connect_existing(runs_dir, run_id)
    try:
        return cluster_summaries(
            conn,
            limit=limit,
            min_score=min_score,
            suspicious_only=suspicious_only,
        )
    finally:
        conn.close()


def _top_focus_clusters(conn: sqlite3.Connection, min_score: float) -> list[str]:
    suspicious = conn.execute(
        """
        SELECT cluster_id
        FROM analysis_clusters
        WHERE is_suspicious = 1 AND fraud_score >= ?
        ORDER BY fraud_score DESC, size DESC, cluster_id ASC
        LIMIT 12;
        """,
        (min_score,),
    ).fetchall()
    if suspicious:
        return [row["cluster_id"] for row in suspicious]
    fallback = conn.execute(
        """
        SELECT cluster_id
        FROM analysis_clusters
        WHERE fraud_score >= ?
        ORDER BY fraud_score DESC, size DESC, cluster_id ASC
        LIMIT 8;
        """,
        (min_score,),
    ).fetchall()
    return [row["cluster_id"] for row in fallback]


def _cluster_nodes(conn: sqlite3.Connection, cluster_ids: list[str], limit: int) -> list[str]:
    if not cluster_ids:
        return []
    placeholders = ",".join("?" for _ in cluster_ids)
    rows = conn.execute(
        f"""
        SELECT an.user_id
        FROM analysis_nodes an
        JOIN analysis_clusters ac ON ac.cluster_id = an.cluster_id
        WHERE an.cluster_id IN ({placeholders})
        ORDER BY ac.is_suspicious DESC, ac.fraud_score DESC, an.weighted_degree DESC, an.user_id ASC
        LIMIT ?;
        """,
        cluster_ids + [limit],
    ).fetchall()
    return [row["user_id"] for row in rows]


def _expand_with_neighbors(
    conn: sqlite3.Connection,
    node_ids: list[str],
    max_nodes: int,
) -> list[str]:
    selected = list(dict.fromkeys(node_ids))
    if not selected or len(selected) >= max_nodes:
        return selected[:max_nodes]

    placeholders = ",".join("?" for _ in selected)
    edge_rows = conn.execute(
        f"""
        SELECT receiver_id AS neighbor_id, SUM(tx_count) AS tx_count, SUM(total_amount) AS total_amount
        FROM v_edge_agg
        WHERE sender_id IN ({placeholders})
        GROUP BY receiver_id
        UNION ALL
        SELECT sender_id AS neighbor_id, SUM(tx_count) AS tx_count, SUM(total_amount) AS total_amount
        FROM v_edge_agg
        WHERE receiver_id IN ({placeholders})
        GROUP BY sender_id;
        """,
        selected + selected,
    ).fetchall()

    neighbor_rank: dict[str, tuple[int, float]] = {}
    for row in edge_rows:
        neighbor_id = row["neighbor_id"]
        if neighbor_id in selected:
            continue
        prior_tx, prior_amount = neighbor_rank.get(neighbor_id, (0, 0.0))
        neighbor_rank[neighbor_id] = (
            prior_tx + int(row["tx_count"]),
            prior_amount + float(row["total_amount"]),
        )

    for neighbor_id, _rank in sorted(
        neighbor_rank.items(),
        key=lambda item: (-item[1][0], -item[1][1], item[0]),
    ):
        if len(selected) >= max_nodes:
            break
        selected.append(neighbor_id)
    return selected


def _node_color(is_suspicious: bool, is_seed_fraud: bool) -> str:
    if is_suspicious:
        return "#ef4444"
    if is_seed_fraud:
        return "#f59e0b"
    return "#38bdf8"


def _fetch_graph_nodes(conn: sqlite3.Connection, node_ids: list[str]) -> list[GraphNode]:
    if not node_ids:
        return []
    placeholders = ",".join("?" for _ in node_ids)
    rows = conn.execute(
        f"""
        SELECT
            an.user_id,
            an.cluster_id,
            an.in_degree,
            an.out_degree,
            an.weighted_degree,
            an.in_tx_count,
            an.out_tx_count,
            an.total_amount_in,
            an.total_amount_out,
            an.is_seed_fraud,
            u.segment,
            ac.size AS cluster_size,
            ac.fraud_score,
            ac.is_suspicious
        FROM analysis_nodes an
        JOIN users u ON u.user_id = an.user_id
        JOIN analysis_clusters ac ON ac.cluster_id = an.cluster_id
        WHERE an.user_id IN ({placeholders})
        ORDER BY ac.is_suspicious DESC, ac.fraud_score DESC, an.weighted_degree DESC, an.user_id ASC;
        """,
        node_ids,
    ).fetchall()
    nodes: list[GraphNode] = []
    for row in rows:
        weighted_degree = int(row["weighted_degree"])
        is_suspicious = bool(row["is_suspicious"])
        is_seed_fraud = bool(row["is_seed_fraud"])
        nodes.append(
            GraphNode(
                id=row["user_id"],
                label=row["user_id"],
                cluster_id=row["cluster_id"],
                segment=row["segment"],
                in_degree=int(row["in_degree"]),
                out_degree=int(row["out_degree"]),
                weighted_degree=weighted_degree,
                in_tx_count=int(row["in_tx_count"]),
                out_tx_count=int(row["out_tx_count"]),
                total_amount_in=round(float(row["total_amount_in"]), 2),
                total_amount_out=round(float(row["total_amount_out"]), 2),
                is_seed_fraud=is_seed_fraud,
                is_suspicious=is_suspicious,
                fraud_score=float(row["fraud_score"]),
                cluster_size=int(row["cluster_size"]),
                size=round(min(7.5, 2.2 + 0.72 * math.log1p(max(1, weighted_degree))), 3),
                color=_node_color(is_suspicious, is_seed_fraud),
                show_label=(is_suspicious and weighted_degree >= 8) or weighted_degree >= 22,
            )
        )
    return nodes


def _fetch_graph_edges(
    conn: sqlite3.Connection,
    node_ids: list[str],
    max_edges: int,
) -> list[GraphEdge]:
    if not node_ids:
        return []
    placeholders = ",".join("?" for _ in node_ids)
    rows = conn.execute(
        f"""
        SELECT
            e.sender_id,
            e.receiver_id,
            e.tx_count,
            e.total_amount,
            e.avg_amount,
            sn.cluster_id AS sender_cluster_id,
            rn.cluster_id AS receiver_cluster_id,
            sc.is_suspicious AS sender_suspicious,
            rc.is_suspicious AS receiver_suspicious
        FROM v_edge_agg e
        JOIN analysis_nodes sn ON sn.user_id = e.sender_id
        JOIN analysis_nodes rn ON rn.user_id = e.receiver_id
        JOIN analysis_clusters sc ON sc.cluster_id = sn.cluster_id
        JOIN analysis_clusters rc ON rc.cluster_id = rn.cluster_id
        WHERE e.sender_id IN ({placeholders}) AND e.receiver_id IN ({placeholders})
        ORDER BY
            (sc.is_suspicious = 1 AND rc.is_suspicious = 1) DESC,
            e.tx_count DESC,
            e.total_amount DESC
        LIMIT ?;
        """,
        node_ids + node_ids + [max_edges],
    ).fetchall()
    edges: list[GraphEdge] = []
    for row in rows:
        suspicious_internal = (
            bool(row["sender_suspicious"])
            and bool(row["receiver_suspicious"])
            and row["sender_cluster_id"] == row["receiver_cluster_id"]
        )
        tx_count = int(row["tx_count"])
        edges.append(
            GraphEdge(
                id=f"{row['sender_id']}->{row['receiver_id']}",
                source=row["sender_id"],
                target=row["receiver_id"],
                tx_count=tx_count,
                total_amount=round(float(row["total_amount"]), 2),
                avg_amount=round(float(row["avg_amount"]), 2),
                is_suspicious_internal=suspicious_internal,
                size=round(min(2.4, 0.35 + 0.32 * math.log1p(max(1, tx_count))), 3),
                color="#f87171" if suspicious_internal else "#4b635b",
            )
        )
    return edges


def _cluster_summaries_for_ids(
    conn: sqlite3.Connection,
    cluster_ids: list[str],
) -> list[ClusterSummary]:
    if not cluster_ids:
        return []
    placeholders = ",".join("?" for _ in cluster_ids)
    rows = conn.execute(
        f"""
        SELECT
            cluster_id, size, internal_edges, internal_tx_count, internal_volume,
            density, ext_in_edges, ext_out_edges, cycle_3_count, cycle_4_count,
            cycle_signal, external_openness, fraud_score, is_suspicious
        FROM analysis_clusters
        WHERE cluster_id IN ({placeholders})
        ORDER BY is_suspicious DESC, fraud_score DESC, size DESC, cluster_id ASC;
        """,
        cluster_ids,
    ).fetchall()
    return _cluster_summaries_from_rows(conn, rows)


def graph_payload(
    run_id: str,
    runs_dir: str | Path = config.DEFAULT_RUNS_DIR,
    max_nodes: int = 220,
    min_score: float = 0.0,
    suspicious_only: bool = False,
    cluster_id: str | None = None,
    node_id: str | None = None,
    expand_neighbors: bool = True,
) -> GraphPayload:
    conn = _connect_existing(runs_dir, run_id)
    try:
        if not _has_analysis(conn):
            raise RuntimeError("Analysis has not been run for this run")

        max_nodes = max(10, min(450, max_nodes))
        focus_mode = "suspicious"

        if node_id:
            exists = conn.execute(
                "SELECT 1 FROM analysis_nodes WHERE user_id = ?;",
                (node_id,),
            ).fetchone()
            if exists is None:
                raise ValueError(f"Unknown node: {node_id}")
            selected = [node_id]
            focus_mode = "node"
        elif cluster_id:
            exists = conn.execute(
                "SELECT 1 FROM analysis_clusters WHERE cluster_id = ?;",
                (cluster_id,),
            ).fetchone()
            if exists is None:
                raise ValueError(f"Unknown cluster: {cluster_id}")
            selected = _cluster_nodes(conn, [cluster_id], max_nodes)
            focus_mode = "cluster"
        else:
            selected = _cluster_nodes(conn, _top_focus_clusters(conn, min_score), max_nodes)

        if suspicious_only and selected:
            placeholders = ",".join("?" for _ in selected)
            selected = [
                row["user_id"]
                for row in conn.execute(
                    f"""
                    SELECT an.user_id
                    FROM analysis_nodes an
                    JOIN analysis_clusters ac ON ac.cluster_id = an.cluster_id
                    WHERE an.user_id IN ({placeholders}) AND ac.is_suspicious = 1
                    ORDER BY ac.fraud_score DESC, an.weighted_degree DESC, an.user_id ASC;
                    """,
                    selected,
                ).fetchall()
            ]

        if expand_neighbors and not suspicious_only:
            selected = _expand_with_neighbors(conn, selected, max_nodes)
        selected = selected[:max_nodes]

        nodes = _fetch_graph_nodes(conn, selected)
        rendered_node_ids = {node.id for node in nodes}
        ordered_node_ids = [node.id for node in nodes]
        edges = _fetch_graph_edges(conn, ordered_node_ids, max_edges=max(120, max_nodes * 5))
        cluster_ids = sorted({node.cluster_id for node in nodes})
        clusters = _cluster_summaries_for_ids(conn, cluster_ids)

        return GraphPayload(
            run_id=run_id,
            nodes=nodes,
            edges=[
                edge
                for edge in edges
                if edge.source in rendered_node_ids and edge.target in rendered_node_ids
            ],
            clusters=clusters,
            focus={
                "mode": focus_mode,
                "cluster_id": cluster_id,
                "node_id": node_id,
                "max_nodes": max_nodes,
                "min_score": min_score,
                "suspicious_only": suspicious_only,
                "expand_neighbors": expand_neighbors,
            },
        )
    finally:
        conn.close()
