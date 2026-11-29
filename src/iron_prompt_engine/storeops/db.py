#!/usr/bin/env python3
"""
MODULE: iron_prompt_engine.storeops.db
PURPOSE: Local SQLite Point-of-Sale & Inventory Database for Store Operations.
"""

from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

DB_FILE = Path(__file__).resolve().parent / "store_inventory.db"


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    target = db_path or DB_FILE
    conn = sqlite3.connect(str(target), timeout=15.0)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=15000;")
        conn.row_factory = sqlite3.Row
    except BaseException:
        conn.close()
        raise
    return conn


def init_database(db_path: Optional[Path] = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS inventory (
                    sku TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    current_stock INTEGER NOT NULL,
                    min_threshold INTEGER NOT NULL,
                    max_shelf_capacity INTEGER NOT NULL,
                    wholesale_cost REAL NOT NULL,
                    retail_price REAL NOT NULL,
                    vendor_id TEXT NOT NULL,
                    case_pack_size INTEGER NOT NULL DEFAULT 1
                )
            """)

            items = [
                ("SKU-MILK-01", "Whole Milk 1 Gallon", "dairy", 4, 8, 24, 3.10, 4.99, "PrairieFarms_Direct", 6),
                ("SKU-ENRG-02", "Monster Energy 16oz Can", "energy_drink", 6, 12, 48, 1.75, 3.29, "CocaCola_Direct", 24),
                ("SKU-WFL-03", "All-Season Windshield Wiper Fluid -20F", "automotive", 3, 6, 18, 2.20, 4.49, "AutoParts_Wholesale", 6),
                ("SKU-CHIP-04", "Doritos Nacho Cheese 9.25oz", "snacks", 14, 10, 30, 2.40, 4.79, "FritoLay_Route", 10),
                ("SKU-WATER-05", "Spring Water 24-Pack Case", "beverage", 2, 5, 15, 3.50, 5.99, "Nestle_Direct", 1),
            ]

            conn.executemany("""
                INSERT OR REPLACE INTO inventory (
                    sku, name, category, current_stock, min_threshold,
                    max_shelf_capacity, wholesale_cost, retail_price, vendor_id, case_pack_size
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, items)
    finally:
        conn.close()


def query_all_items(db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute("SELECT * FROM inventory ORDER BY category, name")
            return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()


def query_items_by_keyword(keyword: str, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    term = f"%{keyword.strip().lower()}%"
    try:
        with conn:
            cursor = conn.execute("""
                SELECT * FROM inventory 
                WHERE LOWER(name) LIKE ? OR LOWER(category) LIKE ? OR LOWER(sku) LIKE ?
            """, (term, term, term))
            return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()
