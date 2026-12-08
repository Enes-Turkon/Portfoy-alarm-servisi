from pathlib import Path
import sqlite3
from typing import Iterable, Optional


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL UNIQUE,
    asset_type TEXT NOT NULL CHECK (asset_type IN ('BIST', 'TEFAS')),
    quantity REAL NOT NULL CHECK (quantity > 0),
    avg_cost REAL NOT NULL CHECK (avg_cost > 0),
    target_price REAL,
    stop_price REAL
);

CREATE TABLE IF NOT EXISTS price_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    asset_type TEXT NOT NULL,
    price REAL NOT NULL CHECK (price > 0),
    as_of_date TEXT NOT NULL,
    source TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(symbol, as_of_date, source)
);

CREATE TABLE IF NOT EXISTS alert_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    alert_type TEXT NOT NULL CHECK (alert_type IN ('TARGET_HIT', 'STOP_HIT')),
    triggered_date TEXT NOT NULL,
    price REAL NOT NULL,
    message TEXT NOT NULL,
    UNIQUE(symbol, alert_type, triggered_date)
);
"""


class PortfolioDatabase:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.init_schema()

    def init_schema(self) -> None:
        with self.conn:
            self.conn.executescript(SCHEMA_SQL)

    def upsert_positions(self, rows: Iterable[dict]) -> None:
        sql = """
        INSERT INTO positions (symbol, asset_type, quantity, avg_cost, target_price, stop_price)
        VALUES (:symbol, :asset_type, :quantity, :avg_cost, :target_price, :stop_price)
        ON CONFLICT(symbol) DO UPDATE SET
            asset_type = excluded.asset_type,
            quantity = excluded.quantity,
            avg_cost = excluded.avg_cost,
            target_price = excluded.target_price,
            stop_price = excluded.stop_price;
        """
        with self.conn:
            self.conn.executemany(sql, list(rows))

    def save_price_idempotent(
        self, symbol: str, asset_type: str, price: float, as_of_date: str, source: str
    ) -> bool:
        sql = """
        INSERT OR IGNORE INTO price_snapshots (symbol, asset_type, price, as_of_date, source)
        VALUES (?, ?, ?, ?, ?);
        """
        with self.conn:
            cur = self.conn.execute(sql, (symbol, asset_type, price, as_of_date, source))
            return cur.rowcount > 0

    def get_latest_price(self, symbol: str) -> Optional[sqlite3.Row]:
        sql = """
        SELECT symbol, asset_type, price, as_of_date, source
        FROM price_snapshots
        WHERE symbol = ?
        ORDER BY as_of_date DESC, id DESC
        LIMIT 1;
        """
        return self.conn.execute(sql, (symbol,)).fetchone()

    def record_alert_once(
        self, symbol: str, alert_type: str, triggered_date: str, price: float, message: str
    ) -> bool:
        sql = """
        INSERT OR IGNORE INTO alert_events (symbol, alert_type, triggered_date, price, message)
        VALUES (?, ?, ?, ?, ?);
        """
        with self.conn:
            cur = self.conn.execute(
                sql, (symbol, alert_type, triggered_date, price, message)
            )
            return cur.rowcount > 0

    def close(self) -> None:
        self.conn.close()