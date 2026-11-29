#!/usr/bin/env python3
"""
MODULE: StoreCompiler
ROLE: Retail operational compiler adapting CoreExecutionPipeline to inventory replenishment.
ARCHITECTURE:
  - ClerkInputGate: Rejects vague orders, filters out corporate filler, extracts item intents.
  - StoreOrderProfile: Formats strict retail deliverables (purchase_order, budget_audit, stock_variance).
  - StoreExecutionCompiler: Binds clerk requests with ground-truth inventory snapshots and budget ceilings.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from enum import Enum
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

# Local import from StoreOps suite
_dir = Path(__file__).resolve().parent
if str(_dir) not in sys.path:
    sys.path.insert(0, str(_dir))

from InventoryProbe import InventoryProbe


class StoreOrderProfile(Enum):
    """Deliverable profiles for retail order generation."""
    PURCHASE_ORDER = "purchase_order"       # Clean tabulated purchase order with quantities, costs, and vendors.
    BUDGET_AUDIT = "budget_audit"           # Financial breakdown: total expenditure vs budget limit with variance.
    RESTOCK_PRIORITY = "restock_priority"   # Urgent deficits: only items below min_threshold ranked by severity.
    DIRECT = "direct"                       # Minimal, line-item order summary.


class ClerkInputGate:
    """
    Pre-flight input validator calibrated for retail employees.
    Rejects empty prompts, non-operational rambling, and corporate filler.
    """
    REJECT_PHRASES: Tuple[str, ...] = (
        "synergy",
        "holistic",
        "paradigm",
        "whatever you think",
        "order everything",
        "best practice",
    )

    ACTION_MARKERS: Tuple[str, ...] = (
        "order", "buy", "restock", "replenish", "check", "audit", "need",
        "low", "get", "reorder", "purchase", "verify", "stock"
    )

    def validate(self, raw_input: str) -> Tuple[bool, str]:
        cleaned = raw_input.strip()

        # Gate 0: Empty buffer check
        if not cleaned:
            return False, "VALIDATION_FAILED: Input request is empty. Please state what items need to be ordered."

        # Gate 1: Non-specific rambling / filler check
        lowered = cleaned.lower()
        for phrase in self.REJECT_PHRASES:
            if phrase in lowered:
                return False, f"VALIDATION_FAILED: Unusable order instruction detected ('{phrase}'). State specific product names or categories."

        # Gate 2: Operational action check
        has_action = any(
            re.search(r"\b" + re.escape(marker) + r"\b", lowered)
            for marker in self.ACTION_MARKERS
        )
        if not has_action:
            return False, "VALIDATION_FAILED: Ambiguous clerk instruction. Please include an action like 'order', 'restock', or 'check'."

        return True, "VALIDATION_PASSED: Clerk request verified."


class StoreExecutionCompiler:
    """
    Commercial operational middleware:
    Clerk Plain English -> Input Sanitization -> Live POS Snapshot -> Strict System Contract -> Model Dispatch.
    """

    def __init__(
        self,
        gate: Optional[ClerkInputGate] = None,
        probe: Optional[InventoryProbe] = None,
        max_order_budget_usd: float = 350.0,
    ) -> None:
        self.gate = gate or ClerkInputGate()
        self.probe = probe or InventoryProbe(max_order_budget_usd=max_order_budget_usd)
        self.max_order_budget_usd = max_order_budget_usd

    def compile(
        self,
        clerk_prompt: str,
        profile: StoreOrderProfile | str = StoreOrderProfile.PURCHASE_ORDER,
        with_inventory: bool = True,
        inventory_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        # 1. Validate employee input
        is_valid, reason = self.gate.validate(clerk_prompt)
        if not is_valid:
            raise ValueError(reason)

        clean_prompt = clerk_prompt.strip()
        prof_enum = profile if isinstance(profile, StoreOrderProfile) else StoreOrderProfile(profile)

        # 2. Extract potential keywords to focus inventory scan
        words = re.findall(r"\b[A-Za-z0-9\-_]+\b", clean_prompt.lower())
        stopwords = {"order", "and", "the", "for", "please", "we", "need", "some", "a", "of", "to", "get", "cases", "case", "cans", "gallons"}
        keywords = [w for w in words if w not in stopwords and len(w) > 2 and not w.isdigit()]

        # 3. Capture real store inventory ground-truth
        inventory_data: Optional[Dict[str, Any]] = None
        inventory_block = ""
        clamp_warnings: List[str] = []

        if with_inventory or inventory_override is not None:
            if inventory_override is not None:
                inventory_data = inventory_override
            else:
                inventory_data = self.probe.poll_vitals(search_keywords=keywords)

            # Check for excessive requested quantities (Failure-Case Guard)
            qty_match = re.search(r"\b(\d+)\s*(cases?|units?|cans?|gallons?|boxes?)?\b", clean_prompt.lower())
            if qty_match:
                raw_num = int(qty_match.group(1))
                unit_type = qty_match.group(2) or "units"
                for item in inventory_data.get("inventory_records", []):
                    case_size = item.get("case_pack_size", 1)
                    mult = case_size if "case" in unit_type else 1
                    total_req = raw_num * mult
                    free_space = item.get("available_shelf_space", 0)
                    cost = item.get("wholesale_cost_usd", 0.0)
                    est_cost = total_req * cost

                    if total_req > free_space or est_cost > self.max_order_budget_usd:
                        clamped_units = min(free_space, int(self.max_order_budget_usd // max(cost, 0.01)))
                        clamp_warnings.append(
                            f"[CONSTRAINT CEILING ENFORCED]: Clerk requested {raw_num} {unit_type} ({total_req} units, est ${est_cost:.2f}) of '{item['name']}'. "
                            f"Exceeds physical shelf space ({free_space} units) and/or store budget limit (${self.max_order_budget_usd:.2f}). "
                            f"Mandatory clamp: Reorder maximum {clamped_units} units (${clamped_units * cost:.2f}). Declare the rejected excess."
                        )

            warning_text = "\n".join(clamp_warnings)
            warning_section = f"\n\n--- [ACTIVE OVER-BUDGET / CAPACITY CLAMP WARNINGS] ---\n{warning_text}\n--------------------------------------------------" if clamp_warnings else ""

            inventory_block = (
                f"\n\n--- [LIVE POS & INVENTORY DATABASE SNAPSHOT] ---\n"
                f"{json.dumps(inventory_data, indent=2)}\n"
                f"--------------------------------------------------"
                f"{warning_section}"
            )

        # 4. Synthesize uncompromising, non-hallucinatory commercial system contract
        system_instruction = (
            "You are an expert retail purchasing auditor and store operations manager. "
            "You operate under strict financial and physical reality constraints: "
            "1. NEVER invent product names, SKUs, vendor names, or prices. Only reference products in the database snapshot. "
            "2. NEVER order more units than `available_shelf_space` (max_shelf_capacity minus current_stock). Cooler/shelf space is physically bounded. "
            "3. Calculate order quantities: `reorder_units = min(available_shelf_space, max_shelf_capacity - current_stock)`. "
            "4. Total wholesale cost (reorder_units * wholesale_cost_usd) MUST NOT exceed the `max_order_budget_usd` budget limit. "
            "5. If budget would be exceeded or excessive quantities requested, clamp the order strictly to physical shelf capacity and authorized budget. "
            "   Explicitly state the clamped quantity and why the excess was rejected under a 'Policy Clamp Notice'. "
            "6. If budget allows, prioritize items with status 'REORDER_REQUIRED' (current_stock < min_threshold). "
            f"Deliverable format: '{prof_enum.value}'. "
            "Output a structured markdown table with columns: [SKU, Product Name, Vendor, Current Stock, Shelf Space, Reorder Units, Wholesale Cost, Line Total]. "
            "Append a 'Budget Summary' showing Total Order Cost vs Budget Limit. "
            "Eliminate conversational preamble, greetings, and speculative filler."
        )

        user_payload = clean_prompt + inventory_block if inventory_block else clean_prompt

        result: Dict[str, Any] = {
            "status": "COMPILED",
            "profile": prof_enum.value,
            "system_instruction": system_instruction,
            "user_prompt": user_payload,
            "user_payload": user_payload,
            "budget_limit_usd": self.max_order_budget_usd,
        }
        if inventory_data is not None:
            result["inventory_snapshot"] = inventory_data

        return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="store-compiler",
        description="StoreCompiler: Commercial middleware translating employee requests into bounded purchase orders."
    )
    parser.add_argument("prompt", nargs="?", default="", help="Clerk order request (e.g. 'order milk and energy drinks')")
    parser.add_argument(
        "-p", "--profile",
        choices=[p.value for p in StoreOrderProfile],
        default=StoreOrderProfile.PURCHASE_ORDER.value,
        help="Order output profile (default: purchase_order)"
    )
    parser.add_argument("--budget", type=float, default=350.0, help="Maximum allowed purchase order budget in USD")
    parser.add_argument("--no-inventory", action="store_true", help="Bypass live POS inventory polling")
    parser.add_argument("--json", action="store_true", help="Output compiled packet as JSON")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    raw_input = args.prompt.strip()
    if not raw_input:
        if not sys.stdin.isatty():
            raw_input = sys.stdin.read().strip()
        else:
            parser.print_help()
            print("\n[!] Error: No clerk request provided.")
            return 1

    compiler = StoreExecutionCompiler(max_order_budget_usd=args.budget)
    try:
        compiled = compiler.compile(
            clerk_prompt=raw_input,
            profile=args.profile,
            with_inventory=not args.no_inventory,
        )
    except ValueError as err:
        print(f"[X] ORDER REJECTED BY MIDDLEWARE: {err}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(compiled, indent=2))
        return 0

    print("=" * 72)
    print("[+] STORE OPERATIONS // COMPILED PURCHASE ORDER PACKET")
    print("=" * 72)
    print(f"STATUS: {compiled['status']} | PROFILE: {compiled['profile']} | BUDGET CAP: ${compiled['budget_limit_usd']:.2f}")
    print("-" * 72)
    print("[*] SYSTEM CONTRACT (ENFORCING ZERO-HALLUCINATION / BUDGET BOUNDS):")
    print(compiled["system_instruction"])
    print("-" * 72)
    print("[*] CLERK REQUEST + LIVE INVENTORY SNAPSHOT:")
    print(compiled["user_payload"])
    print("=" * 72)
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise SystemExit(main())
    else:
        comp = StoreExecutionCompiler()
        test_job = comp.compile("order milk and energy drinks for the weekend")
        print(f"[+] StoreCompiler Self-Test OK: {test_job['status']}")
        print(f"    Profile: {test_job['profile']}")
        print(f"    Target items: {len(test_job['inventory_snapshot']['inventory_records'])}")
