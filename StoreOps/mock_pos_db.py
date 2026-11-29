#!/usr/bin/env python3
"""
MODULE: mock_pos_db
PURPOSE: Local SQLite Point-of-Sale & Inventory Database for Store Operations.
COMPLIANCE: Python standard library sqlite3 only (Zero External Dependencies).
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
    """Initialize inventory schema and seed with 5 representative retail items."""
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

            # Seed data (5 gas station convenience staples)
            items = [
                (
                    "SKU-MILK-01",
                    "Whole Milk 1 Gallon",
                    "dairy",
                    4,      # current_stock
                    8,      # min_threshold (low!)
                    24,     # max_shelf_capacity (cooler space)
                    3.10,   # wholesale_cost
                    4.99,   # retail_price
                    "PrairieFarms_Direct",
                    6       # case_pack_size
                ),
                (
                    "SKU-ENRG-02",
                    "Monster Energy 16oz Can",
                    "energy_drink",
                    6,      # current_stock
                    12,     # min_threshold (low!)
                    48,     # max_shelf_capacity (cooler space)
                    1.75,   # wholesale_cost
                    3.29,   # retail_price
                    "CocaCola_Direct",
                    24      # case_pack_size
                ),
                (
                    "SKU-WFL-03",
                    "All-Season Windshield Wiper Fluid -20F",
                    "automotive",
                    3,      # current_stock
                    6,      # min_threshold (low!)
                    18,     # max_shelf_capacity (outside rack)
                    2.20,   # wholesale_cost
                    4.49,   # retail_price
                    "AutoParts_Wholesale",
                    6       # case_pack_size
                ),
                (
                    "SKU-CHIP-04",
                    "Doritos Nacho Cheese 9.25oz",
                    "snacks",
                    14,     # current_stock
                    10,     # min_threshold (adequate)
                    30,     # max_shelf_capacity
                    2.40,   # wholesale_cost
                    4.79,   # retail_price
                    "FritoLay_Route",
                    10      # case_pack_size
                ),
                (
                    "SKU-WATER-05",
                    "Spring Water 24-Pack Case",
                    "beverage",
                    2,      # current_stock
                    5,      # min_threshold (low!)
                    15,     # max_shelf_capacity (floor display)
                    3.50,   # wholesale_cost
                    5.99,   # retail_price
                    "Nestle_Direct",
                    1       # case_pack_size
                ),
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
    """Return all inventory records as dictionary objects."""
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute("SELECT * FROM inventory ORDER BY category, name")
            return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()


def query_items_by_keyword(keyword: str, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Search items by keyword in name, category, or SKU."""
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


if __name__ == "__main__":
    init_database()
    records = query_all_items()
    print(f"[+] Initialized POS database at {DB_FILE.name}")
    print(f"[+] Seeded {len(records)} retail items:")
    for r in records:
        print(f"    [{r['sku']}] {r['name']:<36} | Stock: {r['current_stock']:2d}/{r['max_shelf_capacity']:2d} | Cost: ${r['wholesale_cost']:.2f} | Vendor: {r['vendor_id']}")
