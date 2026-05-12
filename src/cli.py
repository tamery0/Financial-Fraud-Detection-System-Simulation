"""Command-line interface for the fraud graph mini-product."""

from __future__ import annotations

import argparse
from pathlib import Path
import sqlite3
import sys

from src import config
from src.analysis import AnalysisParams, run_analysis, suspicious_cluster_overlap, top_degree_nodes
from src.db import (
    clear_analysis,
    clear_raw_data,
    connect,
    init_db,
    insert_fraud_rings,
    insert_transactions,
    insert_users,
    reset_db,
)
from src.exporter import export_all
from src.synthetic import as_sql_rows, generate_synthetic_dataset
from src.visualize import build_matplotlib_snapshot, build_pyvis_html


def _existing_rows(conn: sqlite3.Connection, table_name: str) -> int:
    row = conn.execute(f"SELECT COUNT(*) AS count FROM {table_name};").fetchone()
    return int(row["count"])


def cmd_generate_data(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    try:
        if args.reset:
            reset_db(conn)
        else:
            init_db(conn)
            clear_raw_data(conn)
            clear_analysis(conn)

        dataset = generate_synthetic_dataset(
            n_users=args.users,
            n_transactions=args.transactions,
            n_rings=args.rings,
            ring_size=args.ring_size,
            fraud_intensity=args.fraud_intensity,
            seed=args.seed,
            base_timestamp=args.base_timestamp,
        )
        user_rows, tx_rows, ring_rows = as_sql_rows(dataset)

        insert_users(conn, user_rows)
        insert_transactions(conn, tx_rows)
        insert_fraud_rings(conn, ring_rows)

        print(
            "Generated dataset:",
            f"users={len(dataset.users)},",
            f"transactions={len(dataset.transactions)},",
            f"ring_memberships={len(dataset.fraud_rings)},",
            f"db={args.db}",
        )
        return 0
    finally:
        conn.close()


def cmd_analyze(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    try:
        init_db(conn)
        if _existing_rows(conn, "users") == 0 or _existing_rows(conn, "transactions") == 0:
            print("No source data found. Run `generate-data` first.", file=sys.stderr)
            return 1

        params = AnalysisParams(
            threshold=args.threshold,
            alpha=args.alpha,
            beta=args.beta,
            gamma=args.gamma,
            delta=args.delta,
            min_cluster_size=args.min_cluster_size,
        )
        summary = run_analysis(conn, params)
        overlaps = suspicious_cluster_overlap(conn)
        print(
            "Analysis complete:",
            f"nodes={summary.total_nodes},",
            f"edges={summary.total_edges},",
            f"clusters={summary.total_clusters},",
            f"suspicious={summary.suspicious_clusters}",
        )
        if overlaps:
            top = overlaps[0]
            print(
                "Top suspicious cluster:",
                f"{top['cluster_id']} score={top['fraud_score']:.3f} overlaps={top['overlaps']}",
            )
        top_nodes = top_degree_nodes(conn, limit=5)
        print("Top weighted-degree nodes:", [row["user_id"] for row in top_nodes])
        return 0
    finally:
        conn.close()


def cmd_visualize(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    try:
        init_db(conn)
        if _existing_rows(conn, "analysis_clusters") == 0:
            print("No analysis result found. Run `analyze` first.", file=sys.stderr)
            return 1

        html_path = build_pyvis_html(
            conn,
            output_html=args.html,
            max_nodes=args.max_nodes,
        )
        print(f"PyVis HTML generated: {html_path}")

        if args.png:
            png_path = build_matplotlib_snapshot(
                conn,
                output_png=args.png,
                max_nodes=min(args.max_nodes, args.max_png_nodes),
            )
            print(f"Matplotlib PNG generated: {png_path}")

        focus_html_path = build_pyvis_html(
            conn,
            output_html=args.focus_html,
            max_nodes=args.focus_max_nodes,
        )
        print(f"Focused PyVis HTML generated: {focus_html_path}")

        if args.focus_png:
            focus_png_path = build_matplotlib_snapshot(
                conn,
                output_png=args.focus_png,
                max_nodes=args.focus_max_nodes,
            )
            print(f"Focused Matplotlib PNG generated: {focus_png_path}")
        return 0
    finally:
        conn.close()


def cmd_export(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    try:
        init_db(conn)
        if _existing_rows(conn, "analysis_clusters") == 0:
            print("No analysis result found. Run `analyze` first.", file=sys.stderr)
            return 1
        output_paths = export_all(conn, args.output_dir)
        print("Exported files:")
        for p in output_paths:
            print(f"- {p}")
        return 0
    finally:
        conn.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fraud-graph",
        description="SQL-centered fraud graph mini-product",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_generate = subparsers.add_parser(
        "generate-data",
        help="Generate synthetic users/transactions and write into SQLite",
    )
    p_generate.add_argument("--db", type=Path, default=config.DEFAULT_DB_PATH)
    p_generate.add_argument("--users", type=int, default=config.DEFAULT_USERS)
    p_generate.add_argument("--transactions", type=int, default=config.DEFAULT_TRANSACTIONS)
    p_generate.add_argument("--rings", type=int, default=config.DEFAULT_RINGS)
    p_generate.add_argument("--ring-size", type=int, default=config.DEFAULT_RING_SIZE)
    p_generate.add_argument("--fraud-intensity", type=float, default=config.DEFAULT_FRAUD_INTENSITY)
    p_generate.add_argument("--seed", type=int, default=config.DEFAULT_SEED)
    p_generate.add_argument("--base-timestamp", default="2026-01-01T00:00:00")
    p_generate.add_argument(
        "--reset",
        action="store_true",
        help="Drop and recreate schema before generation",
    )
    p_generate.set_defaults(func=cmd_generate_data)

    p_analyze = subparsers.add_parser(
        "analyze",
        help="Run graph analysis (Kosaraju SCC + suspicious scoring)",
    )
    p_analyze.add_argument("--db", type=Path, default=config.DEFAULT_DB_PATH)
    p_analyze.add_argument("--threshold", type=float, default=config.DEFAULT_SCORE_THRESHOLD)
    p_analyze.add_argument("--alpha", type=float, default=config.DEFAULT_ALPHA)
    p_analyze.add_argument("--beta", type=float, default=config.DEFAULT_BETA)
    p_analyze.add_argument("--gamma", type=float, default=config.DEFAULT_GAMMA)
    p_analyze.add_argument("--delta", type=float, default=config.DEFAULT_DELTA)
    p_analyze.add_argument("--min-cluster-size", type=int, default=config.DEFAULT_MIN_CLUSTER_SIZE)
    p_analyze.set_defaults(func=cmd_analyze)

    p_visual = subparsers.add_parser(
        "visualize",
        help="Build PyVis HTML and optional Matplotlib PNG",
    )
    p_visual.add_argument("--db", type=Path, default=config.DEFAULT_DB_PATH)
    p_visual.add_argument("--html", type=Path, default=config.DEFAULT_NETWORK_HTML)
    p_visual.add_argument(
        "--png",
        type=Path,
        default=config.DEFAULT_NETWORK_PNG,
        help="PNG path for static snapshot",
    )
    p_visual.add_argument("--focus-html", type=Path, default=config.DEFAULT_NETWORK_FOCUS_HTML)
    p_visual.add_argument("--focus-png", type=Path, default=config.DEFAULT_NETWORK_FOCUS_PNG)
    p_visual.add_argument("--max-nodes", type=int, default=config.DEFAULT_VIS_MAX_NODES)
    p_visual.add_argument("--max-png-nodes", type=int, default=config.DEFAULT_VIS_MAX_PNG_NODES)
    p_visual.add_argument("--focus-max-nodes", type=int, default=config.DEFAULT_FOCUS_MAX_NODES)
    p_visual.set_defaults(func=cmd_visualize)

    p_export = subparsers.add_parser(
        "export",
        help="Export node/cluster outputs to CSV and JSON",
    )
    p_export.add_argument("--db", type=Path, default=config.DEFAULT_DB_PATH)
    p_export.add_argument("--output-dir", type=Path, default=config.DEFAULT_OUTPUT_DIR)
    p_export.set_defaults(func=cmd_export)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
