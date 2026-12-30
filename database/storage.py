"""Small SQLite outbox used for persistent duplicate detection."""

import json
import sqlite3
from pathlib import Path
from typing import Any


class DealStore:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA busy_timeout=5000")
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS deals (
                listing_id TEXT PRIMARY KEY,
                item_name TEXT NOT NULL,
                categories_json TEXT NOT NULL,
                sale_price TEXT NOT NULL,
                reference_price TEXT NOT NULL,
                discount_percent TEXT NOT NULL,
                currency TEXT NOT NULL,
                listing_url TEXT,
                detected_at TEXT NOT NULL,
                profitability_json TEXT,
                notification_status TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT
            )
            """
        )
        columns = {
            row["name"]
            for row in self._connection.execute("PRAGMA table_info(deals)")
        }
        if "profitability_json" not in columns:
            self._connection.execute(
                "ALTER TABLE deals ADD COLUMN profitability_json TEXT"
            )
        self._connection.commit()

    def reserve(
        self,
        *,
        listing_id: str,
        item_name: str,
        categories: tuple[str, ...],
        sale_price: str,
        reference_price: str,
        discount_percent: str,
        currency: str,
        listing_url: str | None,
        detected_at: str,
        profitability: dict[str, str | None] | None = None,
    ) -> bool:
        cursor = self._connection.execute(
            """
            INSERT OR IGNORE INTO deals (
                listing_id, item_name, categories_json, sale_price,
                reference_price, discount_percent, currency, listing_url,
                detected_at, profitability_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                listing_id,
                item_name,
                json.dumps(categories),
                sale_price,
                reference_price,
                discount_percent,
                currency,
                listing_url,
                detected_at,
                json.dumps(profitability) if profitability is not None else None,
            ),
        )
        self._connection.commit()
        return cursor.rowcount == 1

    def pending(self) -> list[dict[str, Any]]:
        rows = self._connection.execute(
            "SELECT * FROM deals WHERE notification_status = 'pending' "
            "ORDER BY detected_at"
        ).fetchall()
        result = []
        for row in rows:
            deal = dict(row)
            deal["categories"] = json.loads(deal.pop("categories_json"))
            raw_profitability = deal.pop("profitability_json")
            deal["profitability"] = (
                json.loads(raw_profitability) if raw_profitability else None
            )
            result.append(deal)
        return result

    def save_profitability(
        self,
        listing_id: str,
        profitability: dict[str, str | None],
    ) -> None:
        self._connection.execute(
            "UPDATE deals SET profitability_json = ? WHERE listing_id = ?",
            (json.dumps(profitability), listing_id),
        )
        self._connection.commit()

    def mark_notified(self, listing_id: str) -> None:
        self._connection.execute(
            """
            UPDATE deals
            SET notification_status = 'notified', attempts = attempts + 1,
                last_error = NULL
            WHERE listing_id = ?
            """,
            (listing_id,),
        )
        self._connection.commit()

    def record_retry(self, listing_id: str, error: str) -> None:
        self._connection.execute(
            """
            UPDATE deals
            SET attempts = attempts + 1, last_error = ?
            WHERE listing_id = ? AND notification_status = 'pending'
            """,
            (error[:500], listing_id),
        )
        self._connection.commit()

    def mark_failed(self, listing_id: str, error: str) -> None:
        self._connection.execute(
            """
            UPDATE deals
            SET notification_status = 'failed', attempts = attempts + 1,
                last_error = ?
            WHERE listing_id = ? AND notification_status = 'pending'
            """,
            (error[:500], listing_id),
        )
        self._connection.commit()

    def close(self) -> None:
        self._connection.close()
