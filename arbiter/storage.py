from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from typing import Iterator, List, Optional

from .models import DealRun


DEFAULT_DB_PATH = os.environ.get(
    "ARBITER_DB_PATH",
    os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "arbiter.db"),
)


class ArbiterStore:
    """SQLite WAL persistence for commercial deal runs, idempotency cache, and synced ERP orders."""

    def __init__(self, db_path: str = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._init_db()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS deal_runs (
                    run_id TEXT PRIMARY KEY,
                    idempotency_key TEXT UNIQUE,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS erp_orders (
                    erp_order_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    counterparty TEXT NOT NULL,
                    net_acv_usd REAL NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def get_by_idempotency(self, key: str) -> Optional[DealRun]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM deal_runs WHERE idempotency_key = ?", (key,)
            ).fetchone()
            return DealRun.model_validate_json(row["payload_json"]) if row else None

    def get_run(self, run_id: str) -> Optional[DealRun]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM deal_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            return DealRun.model_validate_json(row["payload_json"]) if row else None

    def save_run(self, run: DealRun) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO deal_runs (run_id, idempotency_key, status, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status = excluded.status,
                    payload_json = excluded.payload_json
                """,
                (run.run_id, run.idempotency_key, run.status.value, run.model_dump_json(), run.created_at),
            )

    def list_runs(self, limit: int = 20) -> List[DealRun]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM deal_runs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [DealRun.model_validate_json(r["payload_json"]) for r in rows]

    def record_erp_order(self, erp_order_id: str, run_id: str, counterparty: str, net_acv_usd: float, created_at: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO erp_orders (erp_order_id, run_id, counterparty, net_acv_usd, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (erp_order_id, run_id, counterparty, net_acv_usd, created_at),
            )
