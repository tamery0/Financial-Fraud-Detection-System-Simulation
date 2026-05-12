"""SQLite schema and persistence helpers."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Iterable, Sequence


DROP_SQL = """
DROP VIEW IF EXISTS v_node_degree;
DROP VIEW IF EXISTS v_edge_agg;

DROP TABLE IF EXISTS analysis_nodes;
DROP TABLE IF EXISTS analysis_clusters;
DROP TABLE IF EXISTS fraud_rings;
DROP TABLE IF EXISTS transactions;
DROP TABLE IF EXISTS users;
"""


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    segment TEXT NOT NULL,
    created_at TEXT NOT NULL,
    is_seed_fraud INTEGER NOT NULL CHECK (is_seed_fraud IN (0, 1))
);

CREATE TABLE IF NOT EXISTS transactions (
    tx_id TEXT PRIMARY KEY,
    sender_id TEXT NOT NULL,
    receiver_id TEXT NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0),
    ts TEXT NOT NULL,
    tx_type TEXT NOT NULL,
    risk_label TEXT NOT NULL,
    FOREIGN KEY (sender_id) REFERENCES users(user_id),
    FOREIGN KEY (receiver_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS fraud_rings (
    ring_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    PRIMARY KEY (ring_id, user_id),
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS analysis_clusters (
    cluster_id TEXT PRIMARY KEY,
    size INTEGER NOT NULL,
    internal_edges INTEGER NOT NULL,
    internal_tx_count INTEGER NOT NULL,
    internal_volume REAL NOT NULL,
    density REAL NOT NULL,
    ext_in_edges INTEGER NOT NULL,
    ext_out_edges INTEGER NOT NULL,
    avg_in_degree REAL NOT NULL,
    avg_out_degree REAL NOT NULL,
    cycle_3_count INTEGER NOT NULL,
    cycle_4_count INTEGER NOT NULL,
    cycle_signal REAL NOT NULL,
    external_openness REAL NOT NULL,
    fraud_score REAL NOT NULL,
    is_suspicious INTEGER NOT NULL CHECK (is_suspicious IN (0, 1))
);

CREATE TABLE IF NOT EXISTS analysis_nodes (
    user_id TEXT PRIMARY KEY,
    cluster_id TEXT NOT NULL,
    in_degree INTEGER NOT NULL,
    out_degree INTEGER NOT NULL,
    weighted_degree INTEGER NOT NULL,
    in_tx_count INTEGER NOT NULL,
    out_tx_count INTEGER NOT NULL,
    total_amount_in REAL NOT NULL,
    total_amount_out REAL NOT NULL,
    is_seed_fraud INTEGER NOT NULL CHECK (is_seed_fraud IN (0, 1)),
    FOREIGN KEY (user_id) REFERENCES users(user_id),
    FOREIGN KEY (cluster_id) REFERENCES analysis_clusters(cluster_id)
);

CREATE INDEX IF NOT EXISTS idx_transactions_sender ON transactions(sender_id);
CREATE INDEX IF NOT EXISTS idx_transactions_receiver ON transactions(receiver_id);
CREATE INDEX IF NOT EXISTS idx_transactions_ts ON transactions(ts);

DROP VIEW IF EXISTS v_edge_agg;
CREATE VIEW v_edge_agg AS
SELECT
    sender_id,
    receiver_id,
    COUNT(*) AS tx_count,
    SUM(amount) AS total_amount,
    AVG(amount) AS avg_amount,
    MIN(ts) AS first_ts,
    MAX(ts) AS last_ts
FROM transactions
GROUP BY sender_id, receiver_id;

DROP VIEW IF EXISTS v_node_degree;
CREATE VIEW v_node_degree AS
WITH in_deg AS (
    SELECT
        receiver_id AS user_id,
        COUNT(DISTINCT sender_id) AS in_degree,
        COUNT(*) AS in_tx_count,
        SUM(amount) AS total_amount_in
    FROM transactions
    GROUP BY receiver_id
),
out_deg AS (
    SELECT
        sender_id AS user_id,
        COUNT(DISTINCT receiver_id) AS out_degree,
        COUNT(*) AS out_tx_count,
        SUM(amount) AS total_amount_out
    FROM transactions
    GROUP BY sender_id
)
SELECT
    u.user_id AS user_id,
    COALESCE(in_deg.in_degree, 0) AS in_degree,
    COALESCE(out_deg.out_degree, 0) AS out_degree,
    COALESCE(in_deg.in_tx_count, 0) + COALESCE(out_deg.out_tx_count, 0) AS weighted_degree,
    COALESCE(in_deg.in_tx_count, 0) AS in_tx_count,
    COALESCE(out_deg.out_tx_count, 0) AS out_tx_count,
    COALESCE(in_deg.total_amount_in, 0.0) AS total_amount_in,
    COALESCE(out_deg.total_amount_out, 0.0) AS total_amount_out
FROM users u
LEFT JOIN in_deg ON in_deg.user_id = u.user_id
LEFT JOIN out_deg ON out_deg.user_id = u.user_id;
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Create SQLite connection with row access by name."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create all schema objects."""
    conn.executescript(SCHEMA_SQL)
    conn.commit()


def reset_db(conn: sqlite3.Connection) -> None:
    """Drop and recreate all schema objects."""
    conn.executescript(DROP_SQL)
    conn.executescript(SCHEMA_SQL)
    conn.commit()


def clear_analysis(conn: sqlite3.Connection) -> None:
    """Delete prior analysis outputs."""
    conn.execute("DELETE FROM analysis_nodes;")
    conn.execute("DELETE FROM analysis_clusters;")
    conn.commit()


def clear_raw_data(conn: sqlite3.Connection) -> None:
    """Delete generated source data while preserving schema."""
    conn.execute("DELETE FROM fraud_rings;")
    conn.execute("DELETE FROM transactions;")
    conn.execute("DELETE FROM users;")
    conn.commit()


def insert_users(conn: sqlite3.Connection, rows: Iterable[Sequence[object]]) -> None:
    conn.executemany(
        """
        INSERT INTO users (user_id, segment, created_at, is_seed_fraud)
        VALUES (?, ?, ?, ?);
        """,
        rows,
    )
    conn.commit()


def insert_transactions(conn: sqlite3.Connection, rows: Iterable[Sequence[object]]) -> None:
    conn.executemany(
        """
        INSERT INTO transactions (
            tx_id, sender_id, receiver_id, amount, ts, tx_type, risk_label
        )
        VALUES (?, ?, ?, ?, ?, ?, ?);
        """,
        rows,
    )
    conn.commit()


def insert_fraud_rings(conn: sqlite3.Connection, rows: Iterable[Sequence[object]]) -> None:
    conn.executemany(
        """
        INSERT INTO fraud_rings (ring_id, user_id)
        VALUES (?, ?);
        """,
        rows,
    )
    conn.commit()


def insert_analysis_clusters(conn: sqlite3.Connection, rows: Iterable[Sequence[object]]) -> None:
    conn.executemany(
        """
        INSERT INTO analysis_clusters (
            cluster_id, size, internal_edges, internal_tx_count, internal_volume, density,
            ext_in_edges, ext_out_edges, avg_in_degree, avg_out_degree, cycle_3_count,
            cycle_4_count, cycle_signal, external_openness, fraud_score, is_suspicious
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """,
        rows,
    )
    conn.commit()


def insert_analysis_nodes(conn: sqlite3.Connection, rows: Iterable[Sequence[object]]) -> None:
    conn.executemany(
        """
        INSERT INTO analysis_nodes (
            user_id, cluster_id, in_degree, out_degree, weighted_degree,
            in_tx_count, out_tx_count, total_amount_in, total_amount_out, is_seed_fraud
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """,
        rows,
    )
    conn.commit()
