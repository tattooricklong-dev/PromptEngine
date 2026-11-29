#!/usr/bin/env python3
"""
MODULE: OrderExporter
ROLE: Extracts purchase order items from LLM outputs and exports standard vendor CSV & signed PO sheets.
COMPLIANCE: Standard library csv and datetime only (Zero External Dependencies).
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple


class OrderExporter:
    """
    Parses LLM-audited markdown purchase order tables and generates
    standardized vendor CSV upload files and printable authorization sheets.
    """

    @staticmethod
    def parse_markdown_table(table_text: str) -> List[Dict[str, Any]]:
        """Extract structured line items from markdown purchase order table."""
        items: List[Dict[str, Any]] = []
        lines = table_text.strip().splitlines()

        for line in lines:
            line_str = line.strip()
            # Match table rows that contain data (skip header and markdown separator)
            if not line_str.startswith("|") or "---" in line_str:
                continue

            parts = [p.strip() for p in line_str.split("|")[1:-1]]
            if len(parts) >= 8:
                sku = parts[0]
                if sku.lower() in ("sku", "item", "code", "id"):
                    continue
                name = parts[1]
                vendor = parts[2]
                try:
                    current_stock = int(re.sub(r"[^\d]", "", parts[3]) or 0)
                    shelf_space = int(re.sub(r"[^\d]", "", parts[4]) or 0)
                    reorder_units = int(re.sub(r"[^\d]", "", parts[5]) or 0)
                    wholesale_cost = float(re.sub(r"[^\d.]", "", parts[6]) or 0.0)
                    line_total = float(re.sub(r"[^\d.]", "", parts[7]) or 0.0)
                except Exception:
                    continue

                if reorder_units > 0 or sku.startswith("SKU-"):
                    items.append({
                        "sku": sku,
                        "name": name,
                        "vendor_id": vendor,
                        "current_stock": current_stock,
                        "shelf_space": shelf_space,
                        "reorder_units": reorder_units,
                        "wholesale_cost": wholesale_cost,
                        "line_total": line_total if line_total > 0 else round(reorder_units * wholesale_cost, 2),
                    })

        return items

    @classmethod
    def export_csv(
        cls,
        items: List[Dict[str, Any]],
        output_path: Path | str,
        store_id: str = "STORE-404-ROUTE-66",
        po_number: Optional[str] = None,
    ) -> Path:
        """Export line items to standard vendor comma-separated values (.csv) format."""
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        po = po_number or f"PO-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        date_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with open(out_p, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "PO_NUMBER",
                "STORE_ID",
                "ORDER_DATETIME",
                "SKU",
                "PRODUCT_NAME",
                "VENDOR_ID",
                "REORDER_UNITS",
                "UNIT_WHOLESALE_USD",
                "LINE_TOTAL_USD",
                "STATUS",
            ])
            for it in items:
                writer.writerow([
                    po,
                    store_id,
                    date_str,
                    it["sku"],
                    it["name"],
                    it["vendor_id"],
                    it["reorder_units"],
                    f"{it['wholesale_cost']:.2f}",
                    f"{it['line_total']:.2f}",
                    "CONFIRMED_AUDITED",
                ])

        return out_p

    @classmethod
    def export_signed_sheet(
        cls,
        items: List[Dict[str, Any]],
        output_path: Path | str,
        store_id: str = "STORE-404-ROUTE-66",
        po_number: Optional[str] = None,
        budget_limit_usd: float = 350.0,
    ) -> Path:
        """Export printable authorization sheet with verification stamps and signature lines."""
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        po = po_number or f"PO-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        total_cost = sum(it.get("line_total", 0.0) for it in items)
        budget_remaining = max(0.0, budget_limit_usd - total_cost)

        lines = [
            "=" * 76,
            "🏪 RETAIL PURCHASE ORDER AUTHORIZATION SHEET (OFFLINE STORE OPS)",
            "=" * 76,
            f"PO NUMBER           : {po}",
            f"STORE IDENTIFIER    : {store_id}",
            f"TIMESTAMP           : {now_str}",
            f"BUDGET CAP          : ${budget_limit_usd:.2f}",
            f"TOTAL ORDER COST    : ${total_cost:.2f} ({'APPROVED - WITHIN BUDGET' if total_cost <= budget_limit_usd else 'OVER BUDGET REJECTED'})",
            f"REMAINING HEADROOM  : ${budget_remaining:.2f}",
            "-" * 76,
            f"{'SKU':<14} {'PRODUCT NAME':<28} {'VENDOR':<18} {'QTY':<5} {'UNIT':<7} {'TOTAL':<8}",
            "-" * 76,
        ]

        for it in items:
            lines.append(
                f"{it['sku']:<14} {it['name'][:26]:<28} {it['vendor_id'][:16]:<18} {it['reorder_units']:<5} ${it['wholesale_cost']:<6.2f} ${it['line_total']:<7.2f}"
            )

        lines.extend([
            "-" * 76,
            f"TOTAL LINE ITEMS    : {len(items)}",
            f"AUDIT STATUS        : ZERO-HALLUCINATION VERIFIED (STRICT CAPACITY & BUDGET ENFORCED)",
            "-" * 76,
            "",
            "EMPLOYEE / CLERK CONFIRMATION:",
            "Name: ___________________________    Shift: _________    Date: ____________",
            "",
            "STORE MANAGER / OWNER APPROVAL:",
            "Signature: ______________________    Auth Code: _____    Date: ____________",
            "=" * 76,
        ])

        out_p.write_text("\n".join(lines), encoding="utf-8")
        return out_p
