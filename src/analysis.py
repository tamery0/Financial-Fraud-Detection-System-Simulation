"""Graph analysis pipeline with Kosaraju SCC and fraud scoring."""

from __future__ import annotations

from dataclasses import dataclass
import sqlite3

import networkx as nx

from src import db


@dataclass(frozen=True)
class AnalysisParams:
    threshold: float
    alpha: float
    beta: float
    gamma: float
    delta: float
    min_cluster_size: int


@dataclass(frozen=True)
class AnalysisSummary:
    total_clusters: int
    suspicious_clusters: int
    total_nodes: int
    total_edges: int


def build_graph_from_db(conn: sqlite3.Connection) -> nx.DiGraph:
    """Build a directed graph from aggregated SQL edge view."""
    graph = nx.DiGraph()
    user_rows = conn.execute("SELECT user_id FROM users;").fetchall()
    graph.add_nodes_from(row["user_id"] for row in user_rows)

    edge_rows = conn.execute(
        """
        SELECT sender_id, receiver_id, tx_count, total_amount, avg_amount
        FROM v_edge_agg;
        """
    ).fetchall()

    for row in edge_rows:
        graph.add_edge(
            row["sender_id"],
            row["receiver_id"],
            tx_count=int(row["tx_count"]),
            total_amount=float(row["total_amount"]),
            avg_amount=float(row["avg_amount"]),
        )
    return graph


def _build_adjacency(graph: nx.DiGraph) -> dict[str, list[str]]:
    return {node: list(graph.successors(node)) for node in graph.nodes()}


def _build_transpose(adjacency: dict[str, list[str]]) -> dict[str, list[str]]:
    transpose = {node: [] for node in adjacency}
    for src, neighbors in adjacency.items():
        for dst in neighbors:
            transpose[dst].append(src)
    return transpose


def kosaraju_scc(graph: nx.DiGraph) -> list[set[str]]:
    """Find SCCs in O(V+E) using Kosaraju's algorithm."""
    adjacency = _build_adjacency(graph)
    transpose = _build_transpose(adjacency)

    visited: set[str] = set()
    finish_order: list[str] = []

    def dfs_finish(start: str) -> None:
        stack: list[tuple[str, int]] = [(start, 0)]
        visited.add(start)
        while stack:
            node, index = stack[-1]
            neighbors = adjacency[node]
            if index < len(neighbors):
                nxt = neighbors[index]
                stack[-1] = (node, index + 1)
                if nxt not in visited:
                    visited.add(nxt)
                    stack.append((nxt, 0))
            else:
                finish_order.append(node)
                stack.pop()

    for node in adjacency:
        if node not in visited:
            dfs_finish(node)

    assigned: set[str] = set()
    components: list[set[str]] = []
    for node in reversed(finish_order):
        if node in assigned:
            continue
        comp: set[str] = set()
        stack = [node]
        assigned.add(node)
        while stack:
            cur = stack.pop()
            comp.add(cur)
            for prev in transpose[cur]:
                if prev not in assigned:
                    assigned.add(prev)
                    stack.append(prev)
        components.append(comp)

    components.sort(key=lambda c: (-len(c), min(c)))
    return components


def _canonical_cycle(seq: tuple[str, ...]) -> tuple[str, ...]:
    # Cycles discovered with different start points map to one canonical rotation.
    best = seq
    for i in range(1, len(seq)):
        rotated = seq[i:] + seq[:i]
        if rotated < best:
            best = rotated
    return best


def _count_short_cycles(graph: nx.DiGraph, members: set[str]) -> tuple[int, int]:
    adjacency: dict[str, set[str]] = {
        node: {nbr for nbr in graph.successors(node) if nbr in members}
        for node in members
    }
    cycles_3: set[tuple[str, ...]] = set()
    cycles_4: set[tuple[str, ...]] = set()

    for a in members:
        for b in adjacency[a]:
            if b == a:
                continue
            for c in adjacency[b]:
                if c in (a, b):
                    continue
                if a in adjacency[c]:
                    cycles_3.add(_canonical_cycle((a, b, c)))
                for d in adjacency[c]:
                    if d in (a, b, c):
                        continue
                    if a in adjacency[d]:
                        cycles_4.add(_canonical_cycle((a, b, c, d)))

    return len(cycles_3), len(cycles_4)


def _degree_map(conn: sqlite3.Connection) -> dict[str, dict[str, float]]:
    rows = conn.execute(
        """
        SELECT
            v.user_id,
            v.in_degree,
            v.out_degree,
            v.weighted_degree,
            v.in_tx_count,
            v.out_tx_count,
            v.total_amount_in,
            v.total_amount_out,
            u.is_seed_fraud
        FROM v_node_degree v
        JOIN users u ON u.user_id = v.user_id;
        """
    ).fetchall()
    output: dict[str, dict[str, float]] = {}
    for row in rows:
        output[row["user_id"]] = {
            "in_degree": float(row["in_degree"]),
            "out_degree": float(row["out_degree"]),
            "weighted_degree": float(row["weighted_degree"]),
            "in_tx_count": float(row["in_tx_count"]),
            "out_tx_count": float(row["out_tx_count"]),
            "total_amount_in": float(row["total_amount_in"]),
            "total_amount_out": float(row["total_amount_out"]),
            "is_seed_fraud": float(row["is_seed_fraud"]),
        }
    return output


def run_analysis(conn: sqlite3.Connection, params: AnalysisParams) -> AnalysisSummary:
    """Execute SCC discovery, score clusters, and persist analysis tables."""
    graph = build_graph_from_db(conn)
    components = kosaraju_scc(graph)
    degree_map = _degree_map(conn)

    cluster_rows_raw: list[dict[str, object]] = []
    node_rows: list[tuple[object, ...]] = []

    for idx, members in enumerate(components, start=1):
        cluster_id = f"C{idx:04d}"
        size = len(members)
        internal_edges = 0
        internal_tx_count = 0
        internal_volume = 0.0
        ext_out_edges = 0
        ext_in_edges = 0

        for node in members:
            for dst, data in graph[node].items():
                if dst in members:
                    internal_edges += 1
                    internal_tx_count += int(data.get("tx_count", 1))
                    internal_volume += float(data.get("total_amount", 0.0))
                else:
                    ext_out_edges += 1
            for src in graph.predecessors(node):
                if src not in members:
                    ext_in_edges += 1

        density = 0.0
        if size > 1:
            density = internal_edges / (size * (size - 1))
        avg_in_degree = 0.0
        avg_out_degree = 0.0
        if size > 0:
            avg_in_degree = sum(degree_map[node]["in_degree"] for node in members) / size
            avg_out_degree = sum(degree_map[node]["out_degree"] for node in members) / size

        cycle_3_count, cycle_4_count = _count_short_cycles(graph, members)
        cycle_signal_raw = (cycle_3_count + 1.5 * cycle_4_count) / max(1.0, float(size) * 2.0)
        cycle_signal = min(1.0, cycle_signal_raw)
        external_openness = (ext_in_edges + ext_out_edges) / float(internal_edges + 1)

        cluster_rows_raw.append(
            {
                "cluster_id": cluster_id,
                "members": members,
                "size": size,
                "internal_edges": internal_edges,
                "internal_tx_count": internal_tx_count,
                "internal_volume": internal_volume,
                "density": density,
                "ext_in_edges": ext_in_edges,
                "ext_out_edges": ext_out_edges,
                "avg_in_degree": avg_in_degree,
                "avg_out_degree": avg_out_degree,
                "cycle_3_count": cycle_3_count,
                "cycle_4_count": cycle_4_count,
                "cycle_signal": cycle_signal,
                "external_openness": external_openness,
            }
        )

        for user_id in members:
            dm = degree_map[user_id]
            node_rows.append(
                (
                    user_id,
                    cluster_id,
                    int(dm["in_degree"]),
                    int(dm["out_degree"]),
                    int(dm["weighted_degree"]),
                    int(dm["in_tx_count"]),
                    int(dm["out_tx_count"]),
                    float(dm["total_amount_in"]),
                    float(dm["total_amount_out"]),
                    int(dm["is_seed_fraud"]),
                )
            )

    max_internal_volume = max((row["internal_volume"] for row in cluster_rows_raw), default=1.0)
    max_internal_volume = max(max_internal_volume, 1.0)

    cluster_rows: list[tuple[object, ...]] = []
    suspicious_count = 0
    for row in cluster_rows_raw:
        volume_norm = float(row["internal_volume"]) / max_internal_volume
        openness_norm = min(1.0, float(row["external_openness"]))
        score = (
            params.alpha * float(row["density"])
            + params.beta * float(row["cycle_signal"])
            + params.gamma * volume_norm
            - params.delta * openness_norm
        )
        score = max(0.0, min(1.0, score))
        is_suspicious = int(
            int(row["size"]) >= params.min_cluster_size and score >= params.threshold
        )
        suspicious_count += is_suspicious

        cluster_rows.append(
            (
                row["cluster_id"],
                int(row["size"]),
                int(row["internal_edges"]),
                int(row["internal_tx_count"]),
                round(float(row["internal_volume"]), 2),
                round(float(row["density"]), 6),
                int(row["ext_in_edges"]),
                int(row["ext_out_edges"]),
                round(float(row["avg_in_degree"]), 4),
                round(float(row["avg_out_degree"]), 4),
                int(row["cycle_3_count"]),
                int(row["cycle_4_count"]),
                round(float(row["cycle_signal"]), 6),
                round(float(row["external_openness"]), 6),
                round(score, 6),
                is_suspicious,
            )
        )

    db.clear_analysis(conn)
    db.insert_analysis_clusters(conn, cluster_rows)
    db.insert_analysis_nodes(conn, node_rows)

    return AnalysisSummary(
        total_clusters=len(cluster_rows),
        suspicious_clusters=suspicious_count,
        total_nodes=graph.number_of_nodes(),
        total_edges=graph.number_of_edges(),
    )


def suspicious_cluster_overlap(conn: sqlite3.Connection) -> list[dict[str, object]]:
    """Return overlap stats between suspicious clusters and seeded fraud rings."""
    suspicious = conn.execute(
        """
        SELECT cluster_id, fraud_score
        FROM analysis_clusters
        WHERE is_suspicious = 1
        ORDER BY fraud_score DESC;
        """
    ).fetchall()
    output: list[dict[str, object]] = []
    for cluster in suspicious:
        members = conn.execute(
            "SELECT user_id FROM analysis_nodes WHERE cluster_id = ?;",
            (cluster["cluster_id"],),
        ).fetchall()
        member_ids = [row["user_id"] for row in members]
        if not member_ids:
            continue
        placeholders = ",".join("?" for _ in member_ids)
        overlap_rows = conn.execute(
            f"""
            SELECT ring_id, COUNT(*) AS overlap_count
            FROM fraud_rings
            WHERE user_id IN ({placeholders})
            GROUP BY ring_id
            ORDER BY overlap_count DESC;
            """,
            member_ids,
        ).fetchall()
        output.append(
            {
                "cluster_id": cluster["cluster_id"],
                "fraud_score": float(cluster["fraud_score"]),
                "overlaps": [
                    {"ring_id": row["ring_id"], "count": int(row["overlap_count"])}
                    for row in overlap_rows
                ],
            }
        )
    return output


def top_degree_nodes(
    conn: sqlite3.Connection,
    limit: int = 10,
) -> list[sqlite3.Row]:
    """Convenience query for top weighted-degree nodes."""
    return conn.execute(
        """
        SELECT user_id, weighted_degree, in_degree, out_degree
        FROM v_node_degree
        ORDER BY weighted_degree DESC, user_id ASC
        LIMIT ?;
        """,
        (limit,),
    ).fetchall()


def graph_density(graph: nx.DiGraph) -> float:
    """Directed graph density."""
    n = graph.number_of_nodes()
    if n <= 1:
        return 0.0
    return graph.number_of_edges() / float(n * (n - 1))
