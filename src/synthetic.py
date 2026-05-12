"""Synthetic transaction data generation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import random
from typing import Iterable


TX_TYPES = ("FAST", "EFT", "WALLET", "CRYPTO")
SEGMENTS = ("retail", "merchant", "wallet", "crypto")


@dataclass(frozen=True)
class UserRecord:
    user_id: str
    segment: str
    created_at: str
    is_seed_fraud: int


@dataclass(frozen=True)
class TransactionRecord:
    tx_id: str
    sender_id: str
    receiver_id: str
    amount: float
    ts: str
    tx_type: str
    risk_label: str


@dataclass(frozen=True)
class FraudRingRecord:
    ring_id: str
    user_id: str


@dataclass(frozen=True)
class SyntheticDataset:
    users: list[UserRecord]
    transactions: list[TransactionRecord]
    fraud_rings: list[FraudRingRecord]


def _random_amount(rng: random.Random, is_fraud: bool) -> float:
    if is_fraud:
        value = rng.lognormvariate(5.0, 0.55)
        return round(max(40.0, value), 2)
    value = rng.lognormvariate(3.8, 0.7)
    return round(max(5.0, value), 2)


def _random_timestamp_iso(
    rng: random.Random,
    start_ts: datetime,
    day_span: int = 30,
) -> str:
    minutes = rng.randint(0, day_span * 24 * 60)
    ts = start_ts + timedelta(minutes=minutes)
    return ts.isoformat(timespec="seconds")


def _choose_receiver(rng: random.Random, user_ids: list[str], sender_id: str) -> str:
    candidates = [user_id for user_id in user_ids if user_id != sender_id]
    if not candidates:
        raise ValueError("receiver pool does not contain a valid counterparty")
    return rng.choice(candidates)


def _choose_normal_receiver(
    rng: random.Random,
    receiver_pool: list[str],
    sender_id: str,
    user_rank: dict[str, int],
) -> str:
    sender_rank = user_rank[sender_id]
    upward = [u for u in receiver_pool if u != sender_id and user_rank[u] > sender_rank]
    lateral = [u for u in receiver_pool if u != sender_id and user_rank[u] == sender_rank]
    downward = [u for u in receiver_pool if u != sender_id and user_rank[u] < sender_rank]

    p = rng.random()
    if upward and p < 0.93:
        return rng.choice(upward)
    if lateral and p < 0.99:
        return rng.choice(lateral)
    if downward:
        return rng.choice(downward)
    if upward:
        return rng.choice(upward)
    if lateral:
        return rng.choice(lateral)
    return _choose_receiver(rng, receiver_pool, sender_id)


def _build_rings(
    rng: random.Random,
    user_ids: list[str],
    n_rings: int,
    ring_size: int,
) -> list[tuple[str, list[str]]]:
    if n_rings <= 0 or ring_size <= 2:
        return []
    max_rings = len(user_ids) // ring_size
    ring_count = min(n_rings, max_rings)
    shuffled = list(user_ids)
    rng.shuffle(shuffled)

    rings: list[tuple[str, list[str]]] = []
    for i in range(ring_count):
        members = shuffled[i * ring_size : (i + 1) * ring_size]
        if len(members) < ring_size:
            break
        rings.append((f"R{i + 1:03d}", members))
    return rings


def generate_synthetic_dataset(
    n_users: int,
    n_transactions: int,
    n_rings: int,
    ring_size: int,
    fraud_intensity: float,
    seed: int,
    base_timestamp: str = "2026-01-01T00:00:00",
) -> SyntheticDataset:
    """Generate synthetic users, transactions, and fraud ring memberships."""
    if n_users < 10:
        raise ValueError("n_users must be at least 10")
    if n_transactions < n_users:
        raise ValueError("n_transactions must be >= n_users")

    rng = random.Random(seed)
    user_ids = [f"U{i + 1:05d}" for i in range(n_users)]
    rings = _build_rings(rng, user_ids, n_rings, ring_size)
    ring_member_map: dict[str, str] = {}
    for ring_id, members in rings:
        for user_id in members:
            ring_member_map[user_id] = ring_id
    non_ring_users = [uid for uid in user_ids if uid not in ring_member_map]

    # A soft direction for normal flows helps avoid a single giant SCC.
    user_rank = {user_id: rng.randint(0, 9) for user_id in user_ids}

    created_at = datetime.fromisoformat(base_timestamp).isoformat(timespec="seconds")
    users = [
        UserRecord(
            user_id=user_id,
            segment=SEGMENTS[min(3, user_rank[user_id] // 3)],
            created_at=created_at,
            is_seed_fraud=1 if user_id in ring_member_map else 0,
        )
        for user_id in user_ids
    ]

    fraud_ratio = 0.0
    if rings:
        fraud_ratio = min(0.8, max(0.1, 0.2 + 0.5 * fraud_intensity))
    n_fraud_tx = int(n_transactions * fraud_ratio)
    n_normal_tx = n_transactions - n_fraud_tx

    tx_rows: list[TransactionRecord] = []
    tx_index = 1
    start_ts = datetime.fromisoformat(base_timestamp)

    # Force cyclic ring traffic so SCC/cycle heuristics have a robust signal.
    fraud_plan: list[tuple[str, str, str, str]] = []
    if rings and n_fraud_tx > 0:
        repeats = max(2, int(6 * max(0.2, fraud_intensity)))
        for ring_id, members in rings:
            m = len(members)
            for _ in range(repeats):
                for i, sender in enumerate(members):
                    receiver = members[(i + 1) % m]
                    fraud_plan.append((ring_id, sender, receiver, "seed_fraud"))
                if m >= 4:
                    for i, sender in enumerate(members):
                        receiver = members[(i + 2) % m]
                        if sender != receiver:
                            fraud_plan.append((ring_id, sender, receiver, "seed_fraud"))

    if len(fraud_plan) > n_fraud_tx:
        fraud_plan = rng.sample(fraud_plan, n_fraud_tx)

    for ring_id, sender, receiver, risk_label in fraud_plan:
        tx_rows.append(
            TransactionRecord(
                tx_id=f"T{tx_index:08d}",
                sender_id=sender,
                receiver_id=receiver,
                amount=_random_amount(rng, is_fraud=True),
                ts=_random_timestamp_iso(rng, start_ts),
                tx_type=rng.choice(TX_TYPES),
                risk_label=risk_label,
            )
        )
        tx_index += 1

    remaining_fraud = n_fraud_tx - len(fraud_plan)
    ring_list = list(rings)
    for _ in range(remaining_fraud):
        ring_id, members = rng.choice(ring_list)
        sender = rng.choice(members)
        internal_prob = 0.9
        if non_ring_users and rng.random() > internal_prob:
            receiver = rng.choice(non_ring_users)
            risk_label = "suspicious_bridge"
        else:
            receiver = _choose_receiver(rng, members, sender)
            risk_label = "seed_fraud"
        tx_rows.append(
            TransactionRecord(
                tx_id=f"T{tx_index:08d}",
                sender_id=sender,
                receiver_id=receiver,
                amount=_random_amount(rng, is_fraud=True),
                ts=_random_timestamp_iso(rng, start_ts),
                tx_type=rng.choice(TX_TYPES),
                risk_label=risk_label,
            )
        )
        tx_index += 1

    for _ in range(n_normal_tx):
        if non_ring_users:
            sender = rng.choice(non_ring_users)
            receiver_pool = non_ring_users
        else:
            sender = rng.choice(user_ids)
            receiver_pool = user_ids

        receiver = _choose_normal_receiver(rng, receiver_pool, sender, user_rank)

        tx_rows.append(
            TransactionRecord(
                tx_id=f"T{tx_index:08d}",
                sender_id=sender,
                receiver_id=receiver,
                amount=_random_amount(rng, is_fraud=False),
                ts=_random_timestamp_iso(rng, start_ts),
                tx_type=rng.choice(TX_TYPES),
                risk_label="normal",
            )
        )
        tx_index += 1

    tx_rows.sort(key=lambda row: row.ts)
    # Reassign tx_id after timestamp sort to keep monotonic ordering.
    normalized_tx_rows: list[TransactionRecord] = []
    for i, row in enumerate(tx_rows, start=1):
        normalized_tx_rows.append(
            TransactionRecord(
                tx_id=f"T{i:08d}",
                sender_id=row.sender_id,
                receiver_id=row.receiver_id,
                amount=row.amount,
                ts=row.ts,
                tx_type=row.tx_type,
                risk_label=row.risk_label,
            )
        )

    ring_rows = [
        FraudRingRecord(ring_id=ring_id, user_id=user_id)
        for ring_id, members in rings
        for user_id in members
    ]

    return SyntheticDataset(users=users, transactions=normalized_tx_rows, fraud_rings=ring_rows)


def as_sql_rows(dataset: SyntheticDataset) -> tuple[
    Iterable[tuple[object, ...]],
    Iterable[tuple[object, ...]],
    Iterable[tuple[object, ...]],
]:
    """Convert dataclasses to tuple rows for sqlite executemany."""
    user_rows = [
        (u.user_id, u.segment, u.created_at, u.is_seed_fraud)
        for u in dataset.users
    ]
    tx_rows = [
        (t.tx_id, t.sender_id, t.receiver_id, t.amount, t.ts, t.tx_type, t.risk_label)
        for t in dataset.transactions
    ]
    ring_rows = [(r.ring_id, r.user_id) for r in dataset.fraud_rings]
    return user_rows, tx_rows, ring_rows
