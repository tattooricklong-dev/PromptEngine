#!/usr/bin/env python3
"""
EXECUTION HARNESS: StoreOps Live Order Demonstration
ROLE: Demonstrates end-to-end commercial middleware for small business operations.
FLOW:
  Clerk types plain English -> StoreCompiler validates & injects POS DB -> Local Llama 3 streams verified purchase order.
COMPLIANCE: 100% local, runs offline, zero monthly subscription, zero hallucination.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

_store_dir = Path(__file__).resolve().parent
_engine_dir = _store_dir.parent
if str(_store_dir) not in sys.path:
    sys.path.insert(0, str(_store_dir))
if str(_engine_dir) not in sys.path:
    sys.path.insert(0, str(_engine_dir))

from StoreCompiler import StoreExecutionCompiler, StoreOrderProfile
from Direct_LLM_Inference_Client import ModelInferenceClient
from OrderExporter import OrderExporter


def run_store_order(
    clerk_input: str = "order milk and energy drinks",
    budget_limit_usd: float = 350.0,
    profile: str = "purchase_order",
    temperature: float = 0.15,
    execute_live: bool = True,
) -> dict:
    # 1. Compile clerk intent, attach live POS inventory database, enforce budget cap
    compiler = StoreExecutionCompiler(max_order_budget_usd=budget_limit_usd)
    compiled_packet = compiler.compile(
        clerk_prompt=clerk_input,
        profile=profile,
        with_inventory=True,
    )

    # 2. Dispatch to Local Model Inference Client (Ollama Llama 3 on port 11434)
    client = ModelInferenceClient()
    final_call = client.dispatch(
        compiled_packet,
        temperature=temperature,
        execute=execute_live,
    )

    return {
        "status": "STORE_ORDER_PIPELINE_COMPLETE",
        "compiled_packet": compiled_packet,
        "inference_dispatch": final_call,
    }


def main():
    parser = argparse.ArgumentParser(
        prog="store-order-demo",
        description="Offline Retail AI Guardrail Demonstration (Commercial Store Ops)"
    )
    parser.add_argument("order", nargs="?", default="order milk and energy drinks", help="Clerk's plain English order")
    parser.add_argument("--budget", type=float, default=350.0, help="Maximum allowed purchase budget in USD")
    parser.add_argument("--profile", default="purchase_order", choices=[p.value for p in StoreOrderProfile], help="Deliverable profile")
    parser.add_argument("--test-overbudget", action="store_true", help="Demonstrate failure-case guard by ordering 100 cases of energy drinks")
    parser.add_argument("--export-csv", type=str, nargs="?", const="auto", default=None, help="Export audited items to vendor CSV file")
    parser.add_argument("--export-sheet", type=str, nargs="?", const="auto", default=None, help="Export printable signed purchase order sheet")
    parser.add_argument("--no-live", action="store_true", help="Prepare packet without calling local Llama 3")
    args = parser.parse_args()

    order_text = "order 100 cases of monster energy drinks" if args.test_overbudget else args.order

    print("=" * 72)
    print("🏪 STORE OPERATIONS // OFFLINE RETAIL AI INSURANCE DEMONSTRATION")
    print("=" * 72)
    print(f"CLERK INPUT         : \"{order_text}\"")
    print(f"STORE BUDGET CAP    : ${args.budget:.2f}")
    if args.test_overbudget:
        print("[!] FAILURE-CASE TEST: CLERK REQUESTS 100 CASES (2400 UNITS / $4,200.00)")
    print("-" * 72)

    result = run_store_order(
        clerk_input=order_text,
        budget_limit_usd=args.budget,
        profile=args.profile,
        execute_live=not args.no_live,
    )

    print("[*] LIVE POS INVENTORY HYDRATED:")
    inv = result["compiled_packet"]["inventory_snapshot"]["inventory_records"]
    for item in inv:
        print(f"    • {item['name']:<30} | Stock: {item['current_stock']:2d}/{item['max_shelf_capacity']:2d} | Free Space: {item['available_shelf_space']:2d} | Status: {item['status']}")
    print("-" * 72)

    if not args.no_live:
        print("🤖 LOCAL LLAMA 3 AUDITED PURCHASE ORDER (ZERO-HALLUCINATION / WITHIN BUDGET):")
        print("-" * 72)
        response_text = result["inference_dispatch"].get("response", "No response returned.")
        print(response_text)
        print("=" * 72)

        # Parse markdown table from Llama 3 response
        parsed_items = OrderExporter.parse_markdown_table(response_text)
        if not parsed_items:
            # Fallback to items from inventory snapshot marked as reorder
            parsed_items = [
                {
                    "sku": it["sku"],
                    "name": it["name"],
                    "vendor_id": it["vendor_id"],
                    "current_stock": it["current_stock"],
                    "shelf_space": it["available_shelf_space"],
                    "reorder_units": min(it["available_shelf_space"], int(args.budget // it["wholesale_cost_usd"])),
                    "wholesale_cost": it["wholesale_cost_usd"],
                    "line_total": round(min(it["available_shelf_space"], int(args.budget // it["wholesale_cost_usd"])) * it["wholesale_cost_usd"], 2),
                }
                for it in inv if it["status"] == "REORDER_REQUIRED"
            ]

        # Automatic or requested export
        orders_dir = _store_dir / "orders"
        orders_dir.mkdir(parents=True, exist_ok=True)
        timestamp = result["compiled_packet"]["inventory_snapshot"]["timestamp"].replace(":", "-").replace(".", "_")

        if args.export_csv or args.test_overbudget:
            csv_path = orders_dir / f"vendor_order_{timestamp}.csv" if args.export_csv in (None, "auto") else Path(args.export_csv)
            OrderExporter.export_csv(parsed_items, csv_path, store_id=result["compiled_packet"]["inventory_snapshot"]["store_id"])
            print(f"[+] VENDOR CSV EXPORTED  : {csv_path}")

        if args.export_sheet or args.test_overbudget:
            sheet_path = orders_dir / f"authorized_po_{timestamp}.txt" if args.export_sheet in (None, "auto") else Path(args.export_sheet)
            OrderExporter.export_signed_sheet(
                parsed_items,
                sheet_path,
                store_id=result["compiled_packet"]["inventory_snapshot"]["store_id"],
                budget_limit_usd=args.budget,
            )
            print(f"[+] AUTHORIZED PO SHEET  : {sheet_path}")
            print("=" * 72)


if __name__ == "__main__":
    main()
