"""Visualization helpers for PyVis and optional Matplotlib snapshots."""

from __future__ import annotations

import math
import os
from pathlib import Path
import sqlite3
from typing import Any

import networkx as nx
from pyvis.network import Network


def _fetch_nodes_for_visualization(
    conn: sqlite3.Connection,
    max_nodes: int,
) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT
            an.user_id,
            an.cluster_id,
            an.in_degree,
            an.out_degree,
            an.weighted_degree,
            an.is_seed_fraud,
            ac.fraud_score,
            ac.is_suspicious
        FROM analysis_nodes an
        JOIN analysis_clusters ac ON ac.cluster_id = an.cluster_id
        ORDER BY ac.is_suspicious DESC, ac.fraud_score DESC, an.weighted_degree DESC
        LIMIT ?;
        """,
        (max_nodes,),
    ).fetchall()


def _fetch_edges_for_nodes(
    conn: sqlite3.Connection,
    node_ids: list[str],
) -> list[sqlite3.Row]:
    if not node_ids:
        return []
    placeholders = ",".join("?" for _ in node_ids)
    return conn.execute(
        f"""
        SELECT sender_id, receiver_id, tx_count, total_amount
        FROM v_edge_agg
        WHERE sender_id IN ({placeholders}) AND receiver_id IN ({placeholders});
        """,
        node_ids + node_ids,
    ).fetchall()


def _node_color(is_suspicious: int, is_seed_fraud: int) -> str:
    if is_suspicious:
        return "#d73027"
    if is_seed_fraud:
        return "#fdae61"
    return "#4575b4"


def build_pyvis_html(
    conn: sqlite3.Connection,
    output_html: str | Path,
    max_nodes: int = 600,
    height: str = "820px",
    width: str = "100%",
) -> Path:
    nodes = _fetch_nodes_for_visualization(conn, max_nodes=max_nodes)
    node_ids = [row["user_id"] for row in nodes]
    edges = _fetch_edges_for_nodes(conn, node_ids)

    output_path = Path(output_html)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    net = Network(height=height, width=width, directed=True, bgcolor="#f8fafc", font_color="#111827")
    net.barnes_hut(gravity=-22000, central_gravity=0.2, spring_length=130, spring_strength=0.05)

    node_meta: dict[str, dict[str, Any]] = {}
    for row in nodes:
        title = (
            f"<b>{row['user_id']}</b><br>"
            f"cluster: {row['cluster_id']}<br>"
            f"weighted_degree: {row['weighted_degree']}<br>"
            f"in/out: {row['in_degree']} / {row['out_degree']}<br>"
            f"fraud_score(cluster): {row['fraud_score']:.3f}"
        )
        size = 8.0 + 3.0 * math.log1p(max(1, int(row["weighted_degree"])))
        color = _node_color(int(row["is_suspicious"]), int(row["is_seed_fraud"]))
        net.add_node(
            row["user_id"],
            label=row["user_id"],
            title=title,
            size=size,
            color=color,
        )
        node_meta[row["user_id"]] = {
            "is_suspicious": int(row["is_suspicious"]),
            "is_seed_fraud": int(row["is_seed_fraud"]),
        }

    for edge in edges:
        is_hot = (
            node_meta.get(edge["sender_id"], {}).get("is_suspicious", 0) == 1
            and node_meta.get(edge["receiver_id"], {}).get("is_suspicious", 0) == 1
        )
        width_val = 1.0 + math.log1p(max(1, int(edge["tx_count"])))
        color = "#b91c1c" if is_hot else "#9ca3af"
        net.add_edge(
            edge["sender_id"],
            edge["receiver_id"],
            value=float(edge["tx_count"]),
            width=width_val,
            color=color,
            title=f"tx_count={edge['tx_count']}, total_amount={edge['total_amount']:.2f}",
        )

    net.set_options(
        """
        var options = {
          "interaction": {"hover": true, "navigationButtons": true},
          "nodes": {"font": {"size": 10}},
          "edges": {"arrows": {"to": {"enabled": true, "scaleFactor": 0.45}}, "smooth": false}
        }
        """
    )
    net.write_html(str(output_path), open_browser=False, notebook=False)
    return output_path


def build_matplotlib_snapshot(
    conn: sqlite3.Connection,
    output_png: str | Path,
    max_nodes: int = 250,
) -> Path:
    mpl_cache_dir = Path("outputs/.mplconfig")
    mpl_cache_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(mpl_cache_dir.resolve()))

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    nodes = _fetch_nodes_for_visualization(conn, max_nodes=max_nodes)
    node_ids = [row["user_id"] for row in nodes]
    edges = _fetch_edges_for_nodes(conn, node_ids)

    graph = nx.DiGraph()
    for row in nodes:
        graph.add_node(
            row["user_id"],
            color=_node_color(int(row["is_suspicious"]), int(row["is_seed_fraud"])),
            size=60 + 16 * math.log1p(max(1, int(row["weighted_degree"]))),
        )
    for row in edges:
        graph.add_edge(
            row["sender_id"],
            row["receiver_id"],
            width=0.3 + 0.4 * math.log1p(max(1, int(row["tx_count"]))),
        )

    output_path = Path(output_png)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    plt.figure(figsize=(14, 10))
    pos = nx.spring_layout(graph, seed=42, k=0.6 / max(1, math.sqrt(graph.number_of_nodes())))
    node_colors = [graph.nodes[node]["color"] for node in graph.nodes]
    node_sizes = [graph.nodes[node]["size"] for node in graph.nodes]
    edge_widths = [graph.edges[edge]["width"] for edge in graph.edges]
    nx.draw_networkx_nodes(graph, pos, node_color=node_colors, node_size=node_sizes, alpha=0.95)
    nx.draw_networkx_edges(
        graph,
        pos,
        width=edge_widths,
        alpha=0.5,
        arrows=True,
        arrowsize=8,
        connectionstyle="arc3,rad=0.04",
    )
    plt.title("Financial Transaction Graph (Suspicious SCCs highlighted)", fontsize=12)
    plt.axis("off")
    plt.tight_layout()
    plt.savefig(output_path, dpi=180)
    plt.close()

    return output_path
