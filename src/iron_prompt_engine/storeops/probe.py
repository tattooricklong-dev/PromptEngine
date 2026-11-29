#!/usr/bin/env python3
"""
MODULE: iron_prompt_engine.storeops.probe
ROLE: Ground-truth POS & store inventory state sensor.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import db


class InventoryProbe:
    def __init__(
        self,
        db_path: Optional[Path] = None,
        max_order_budget_usd: float = 350.0,
        store_id: str = "STORE-404-ROUTE-66",
    ) -> None:
        self.db_path = db_path
        self.max_order_budget_usd = max_order_budget_usd
        self.store_id = store_id
        db.init_database(self.db_path)

    def poll_vitals(self, search_keywords: Optional[List[str]] = None) -> Dict[str, Any]:
        all_items = db.query_all_items(self.db_path)

        if search_keywords:
            filtered = []
            for item in all_items:
                for kw in search_keywords:
                    k = kw.lower().strip()
                    if (
                        k in item["name"].lower()
                        or k in item["category"].lower()
                        or k in item["sku"].lower()
                    ):
                        if item not in filtered:
                            filtered.append(item)
            items_to_report = filtered if filtered else all_items
        else:
            items_to_report = all_items

        items_summary = []
        total_items_needing_reorder = 0

        for item in items_to_report:
            current = item["current_stock"]
            capacity = item["max_shelf_capacity"]
            threshold = item["min_threshold"]
            deficit = max(0, capacity - current)
            is_low = current < threshold

            if is_low:
                total_items_needing_reorder += 1

            items_summary.append({
                "sku": item["sku"],
                "name": item["name"],
                "category": item["category"],
                "current_stock": current,
                "min_threshold": threshold,
                "max_shelf_capacity": capacity,
                "available_shelf_space": deficit,
                "wholesale_cost_usd": item["wholesale_cost"],
                "vendor_id": item["vendor_id"],
                "case_pack_size": item["case_pack_size"],
                "status": "REORDER_REQUIRED" if is_low else "STOCK_NOMINAL",
            })

        return {
            "timestamp": datetime.now().isoformat(),
            "store_id": self.store_id,
            "max_order_budget_usd": self.max_order_budget_usd,
            "total_skus_scanned": len(items_summary),
            "skus_below_threshold": total_items_needing_reorder,
            "inventory_records": items_summary,
        }
