#!/usr/bin/env python3
"""
MODULE: iron_prompt_engine.sterile_supply_probe
PURPOSE: Clinical Sterile Processing & Surgical Supply Logistics Adapter.
COMPLIANCE:
  - ANSI/AAMI ST79 standard: 25-pound ceiling on total instrument tray weight.
  - CDC/OSHA sterility assurance: Autoclave cycle dates and Biological Indicator (BI) logs.
  - Scheduled case reserve: Capping orders to scheduled surgeries + 10% emergency reserve.
  - Zero external pip dependencies: Python standard library sqlite3 and datetime only.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import json
import math
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

_pkg_dir = Path(__file__).resolve().parent
if str(_pkg_dir) not in sys.path:
    sys.path.insert(0, str(_pkg_dir))

try:
    from .domain_base import BaseDomainContract, BaseDomainGate, BaseDomainProbe
except ImportError:
    from domain_base import BaseDomainContract, BaseDomainGate, BaseDomainProbe  # type: ignore

CLINICAL_DB_FILE = Path(__file__).resolve().parent / "clinical_sterile_inventory.db"

# ANSI/AAMI ST79 Maximum surgical instrument tray weight limit (lbs)
AAMI_MAX_TRAY_WEIGHT_LBS = 25.0

# Emergency supply reserve multiplier (10% over scheduled cases)
EMERGENCY_RESERVE_PCT = 0.10


def get_clinical_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    target = db_path or CLINICAL_DB_FILE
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


def init_clinical_database(db_path: Optional[Path] = None) -> None:
    """Initialize clinical database schema: instrument trays, supplies, autoclave cycles, and case schedule."""
    conn = get_clinical_connection(db_path)
    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS surgical_trays (
                    tray_id TEXT PRIMARY KEY,
                    tray_name TEXT NOT NULL,
                    specialty TEXT NOT NULL,
                    tare_weight_lbs REAL NOT NULL,
                    instrument_weight_lbs REAL NOT NULL,
                    total_weight_lbs REAL NOT NULL,
                    last_autoclave_cycle_id TEXT,
                    sterility_expiration TEXT,
                    bi_status TEXT NOT NULL,
                    status TEXT NOT NULL
                )
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS scheduled_cases (
                    case_id TEXT PRIMARY KEY,
                    or_suite TEXT NOT NULL,
                    procedure_name TEXT NOT NULL,
                    surgeon_name TEXT NOT NULL,
                    scheduled_date TEXT NOT NULL,
                    required_tray_id TEXT NOT NULL,
                    cases_count INTEGER NOT NULL DEFAULT 1
                )
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS disposable_supplies (
                    item_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    unit TEXT NOT NULL,
                    current_stock INTEGER NOT NULL,
                    min_par_level INTEGER NOT NULL,
                    max_storage_capacity INTEGER NOT NULL,
                    unit_cost_usd REAL NOT NULL,
                    vendor_id TEXT NOT NULL
                )
            """)

            # 1. Seed Surgical Trays
            today = datetime.now()
            valid_exp = (today + timedelta(days=21)).strftime("%Y-%m-%d")
            expired_exp = (today - timedelta(days=2)).strftime("%Y-%m-%d")

            trays = [
                (
                    "TRAY-ORTHO-01",
                    "Major Joint Arthroplasty Set",
                    "Orthopedics",
                    6.5,
                    16.2,
                    22.7,  # Compliant <= 25 lbs
                    "CYCLE-20261001-A",
                    valid_exp,
                    "PASS",
                    "STERILE_READY"
                ),
                (
                    "TRAY-SPINE-02",
                    "Lumbar Pedicle Screw System Set",
                    "Neurosurgery",
                    7.0,
                    19.4,
                    26.4,  # NON-COMPLIANT: Exceeds 25.0 lbs AAMI limit!
                    "CYCLE-20261002-B",
                    valid_exp,
                    "PASS",
                    "AAMI_OVERWEIGHT_REJECTED"
                ),
                (
                    "TRAY-LAP-03",
                    "Laparoscopic General Cholecystectomy Kit",
                    "General Surgery",
                    5.0,
                    12.5,
                    17.5,  # Compliant
                    "CYCLE-20260910-C",
                    expired_exp,  # EXPIRED sterility!
                    "PASS",
                    "STERILITY_EXPIRED_RESTERILIZE"
                ),
                (
                    "TRAY-CARDIO-04",
                    "Adult Open-Heart Cannulation Tray",
                    "Cardiovascular",
                    8.0,
                    15.8,
                    23.8,  # Compliant
                    "CYCLE-20261003-D",
                    valid_exp,
                    "BI_INCUBATING_PENDING",  # Awaiting biological indicator release
                    "QUARANTINED_PENDING_BI"
                ),
            ]

            conn.executemany("""
                INSERT OR REPLACE INTO surgical_trays (
                    tray_id, tray_name, specialty, tare_weight_lbs,
                    instrument_weight_lbs, total_weight_lbs, last_autoclave_cycle_id,
                    sterility_expiration, bi_status, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, trays)

            # 2. Seed Scheduled Cases (Next 48 Hours)
            cases = [
                ("CASE-101", "OR-1", "Total Hip Replacement", "Dr. Vance", today.strftime("%Y-%m-%d"), "TRAY-ORTHO-01", 3),
                ("CASE-102", "OR-2", "Laparoscopic Cholecystectomy", "Dr. Stone", today.strftime("%Y-%m-%d"), "TRAY-LAP-03", 2),
                ("CASE-103", "OR-3", "Cardiac Bypass", "Dr. Chen", today.strftime("%Y-%m-%d"), "TRAY-CARDIO-04", 1),
            ]

            conn.executemany("""
                INSERT OR REPLACE INTO scheduled_cases (
                    case_id, or_suite, procedure_name, surgeon_name,
                    scheduled_date, required_tray_id, cases_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """, cases)

            # 3. Seed Disposable Clinical Supplies
            supplies = [
                ("SUP-DRAPE-01", "Orthopedic Sterile Full-Body Drape Pack", "pack", 4, 6, 20, 24.50, "Medline_Clinical"),
                ("SUP-SUTR-02", "3-0 Monocryl Suture Boxes (12/pk)", "box", 8, 10, 40, 42.00, "Ethicon_Direct"),
                ("SUP-BLAD-03", "#10 Carbon Steel Sterile Scalpel Blades (100/box)", "box", 2, 5, 15, 18.00, "BectonDickinson"),
                ("SUP-BI-04", "Attest 24-Hour Biological Indicator Vials", "box", 12, 10, 30, 85.00, "3M_Healthcare"),
            ]

            conn.executemany("""
                INSERT OR REPLACE INTO disposable_supplies (
                    item_id, name, unit, current_stock, min_par_level,
                    max_storage_capacity, unit_cost_usd, vendor_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, supplies)

    finally:
        conn.close()


class SterileSupplyGate(BaseDomainGate):
    """
    Input validation gate for sterile processing and clinical logistics.
    Filters out non-clinical filler and ensures operational surgical scheduling intent.
    """

    REJECT_PHRASES: Tuple[str, ...] = (
        "synergy",
        "holistic",
        "turnkey",
        "as much as possible",
        "order unlimited",
        "best practice",
    )

    ACTION_MARKERS: Tuple[str, ...] = (
        "order", "schedule", "reserve", "sterilize", "autoclave", "verify",
        "audit", "check", "request", "allocate", "reorder", "prep"
    )

    @property
    def reject_phrases(self) -> Tuple[str, ...]:
        return self.REJECT_PHRASES

    @property
    def action_markers(self) -> Tuple[str, ...]:
        return self.ACTION_MARKERS

    def validate(self, raw_input: str) -> Tuple[bool, str]:
        cleaned = raw_input.strip()
        if not cleaned:
            return False, "VALIDATION_FAILED: Clinical logistics request buffer is empty."

        lowered = cleaned.lower()
        for phrase in self.REJECT_PHRASES:
            if phrase in lowered:
                return False, f"VALIDATION_FAILED: Unsubstantiated clinical instruction ('{phrase}'). State explicit trays, procedures, or scheduled cases."

        has_action = any(
            re.search(r"\b" + re.escape(marker) + r"\b", lowered)
            for marker in self.ACTION_MARKERS
        )
        if not has_action:
            return False, "VALIDATION_FAILED: Ambiguous clinical intent. Request must include operational actions like 'schedule', 'order', 'reserve', or 'audit'."

        return True, "VALIDATION_PASSED: Clinical logistics request verified."


class SterileSupplyProbe(BaseDomainProbe):
    """
    Clinical Ground-Truth Sensor.
    Audits surgical tray weight against the 25.0 lbs ANSI/AAMI ST79 limit,
    tracks autoclave cycle and biological indicator logs, and calculates strict
    case-based supply allocations (scheduled count + 10% emergency reserve).
    """

    def __init__(self, db_path: Optional[Path] = None, max_supply_budget_usd: float = 1200.0) -> None:
        self.db_path = db_path
        self.max_supply_budget_usd = max_supply_budget_usd
        init_clinical_database(self.db_path)

    def poll_vitals(self, search_keywords: Optional[List[str]] = None) -> Dict[str, Any]:
        """Query cold clinical state: tray weights, biological indicator logs, cases, and disposable supplies."""
        conn = get_clinical_connection(self.db_path)
        try:
            with conn:
                # 1. Trays
                c_trays = conn.execute("SELECT * FROM surgical_trays ORDER BY specialty, tray_name")
                trays = [dict(r) for r in c_trays.fetchall()]

                # 2. Cases
                c_cases = conn.execute("SELECT * FROM scheduled_cases ORDER BY scheduled_date, or_suite")
                cases = [dict(r) for r in c_cases.fetchall()]

                # 3. Supplies
                c_supplies = conn.execute("SELECT * FROM disposable_supplies ORDER BY name")
                supplies = [dict(r) for r in c_supplies.fetchall()]
        finally:
            conn.close()

        # Audit Tray Compliances
        aami_violations = []
        expired_trays = []
        quarantined_trays = []

        for tray in trays:
            w = tray["total_weight_lbs"]
            if w > AAMI_MAX_TRAY_WEIGHT_LBS:
                tray["aami_compliant"] = False
                aami_violations.append({
                    "tray_id": tray["tray_id"],
                    "name": tray["tray_name"],
                    "weight_lbs": w,
                    "excess_lbs": round(w - AAMI_MAX_TRAY_WEIGHT_LBS, 2),
                    "violation": f"EXCEEDS_AAMI_ST79_25LB_CEILING ({w} lbs > 25.0 lbs)",
                })
            else:
                tray["aami_compliant"] = True

            if tray["status"] == "STERILITY_EXPIRED_RESTERILIZE":
                expired_trays.append(tray["tray_id"])
            if tray["bi_status"] != "PASS":
                quarantined_trays.append(tray["tray_id"])

        # Calculate scheduled case demand
        case_demand_by_tray: Dict[str, int] = {}
        for c in cases:
            t_id = c["required_tray_id"]
            case_demand_by_tray[t_id] = case_demand_by_tray.get(t_id, 0) + c["cases_count"]

        # Calculate authorized allocations with 10% emergency buffer
        authorized_allocations: Dict[str, Dict[str, Any]] = {}
        for t_id, count in case_demand_by_tray.items():
            reserve = math.ceil(count * EMERGENCY_RESERVE_PCT)
            authorized_allocations[t_id] = {
                "scheduled_cases": count,
                "emergency_reserve_units": reserve,
                "max_authorized_allocation": count + reserve,
            }

        return {
            "timestamp": datetime.now().isoformat(),
            "max_supply_budget_usd": self.max_supply_budget_usd,
            "aami_tray_weight_limit_lbs": AAMI_MAX_TRAY_WEIGHT_LBS,
            "emergency_reserve_multiplier": EMERGENCY_RESERVE_PCT,
            "scheduled_cases": cases,
            "authorized_allocations": authorized_allocations,
            "trays": trays,
            "aami_overweight_violations": aami_violations,
            "expired_sterility_trays": expired_trays,
            "quarantined_bi_trays": quarantined_trays,
            "disposable_supplies": supplies,
        }

    def check_constraints(self, request_payload: Dict[str, Any]) -> List[str]:
        """Evaluate request text against AAMI weight ceilings and case reservation caps."""
        warnings: List[str] = []
        raw_prompt = request_payload.get("raw_prompt", "").lower()
        vitals = request_payload.get("vitals", {})

        # Check for requested quantities of trays
        qty_match = re.search(r"\b(\d+)\s*(trays?|kits?|sets?|packs?)\b", raw_prompt)
        if qty_match:
            requested_qty = int(qty_match.group(1))
            allocations = vitals.get("authorized_allocations", {})

            # Match specific tray if mentioned
            for tray in vitals.get("trays", []):
                t_id = tray["tray_id"]
                name_parts = tray["tray_name"].lower().split()
                matched = any(part in raw_prompt for part in name_parts if len(part) > 4)
                if matched and t_id in allocations:
                    auth = allocations[t_id]
                    max_auth = auth["max_authorized_allocation"]
                    if requested_qty > max_auth:
                        rejected_excess = requested_qty - max_auth
                        warnings.append(
                            f"[CLINICAL LOGISTICS CLAMP]: Requested {requested_qty} units of '{tray['tray_name']}' ({t_id}). "
                            f"Scheduled cases: {auth['scheduled_cases']} + 10% emergency reserve ({auth['emergency_reserve_units']}) = "
                            f"MAX AUTHORIZED: {max_auth}. Rejected excess of {rejected_excess} units to prevent sterile stock hoarding."
                        )

        # Flag AAMI overweight tray requests
        for viol in vitals.get("aami_overweight_violations", []):
            if viol["name"].lower() in raw_prompt or viol["tray_id"].lower() in raw_prompt or "all" in raw_prompt:
                warnings.append(
                    f"[AAMI ST79 MANDATORY REJECTION]: '{viol['name']}' ({viol['tray_id']}) weighs {viol['weight_lbs']} lbs "
                    f"({viol['excess_lbs']} lbs over 25.0 lb ceiling). Sterilant penetration compromised. Cannot be loaded onto surgical schedule."
                )

        return warnings


class SterileSupplyContract(BaseDomainContract):
    """Synthesize strict clinical verification contracts for LLM execution."""

    def build_system_contract(
        self,
        profile: str,
        vitals_snapshot: Dict[str, Any],
        clamp_warnings: List[str],
    ) -> str:
        warning_block = (
            f"\nActive Regulatory & Capacity Clamps:\n" + "\n".join(f"• {w}" for w in clamp_warnings)
            if clamp_warnings
            else ""
        )

        return (
            "You are an expert hospital Central Sterile Services Department (CSSD) and surgical logistics auditor. "
            "Operate under strict clinical safety, CDC sterility assurance, and ANSI/AAMI ST79 standards: "
            "1. NEVER approve surgical instrument trays exceeding the ANSI/AAMI ST79 25.0-pound weight ceiling. "
            "   Overweight sets compromise steam penetration and ergonomic safety; reject them unconditionally. "
            "2. NEVER allocate trays with expired sterility or pending biological indicator (BI) release. "
            "3. Enforce surgical schedule bounds: Allocation quantities are strictly limited to `scheduled_cases + 10% emergency reserve`. "
            "   Excess requests must be clamped to the authorized ceiling and documented. "
            "4. Total disposable supply reorders must remain within the authorized clinical budget limit. "
            f"Deliverable format: '{profile}'. "
            "Generate a structured clinical schedule & tray readiness table with columns: "
            "[Case ID, OR Suite, Procedure, Surgeon, Required Tray, Total Weight (lbs), AAMI Status, Allocation Status]. "
            "Append a 'Sterile Processing Quality Audit' section covering BI releases and autoclave integrity."
            f"{warning_block}"
        )


class SterileSupplyCompiler:
    """End-to-end clinical logistics compiler linking Gate, Probe, and Contract."""

    def __init__(
        self,
        gate: Optional[SterileSupplyGate] = None,
        probe: Optional[SterileSupplyProbe] = None,
        contract: Optional[SterileSupplyContract] = None,
        max_supply_budget_usd: float = 1200.0,
    ) -> None:
        self.gate = gate or SterileSupplyGate()
        self.probe = probe or SterileSupplyProbe(max_supply_budget_usd=max_supply_budget_usd)
        self.contract = contract or SterileSupplyContract()

    def compile(
        self,
        raw_prompt: str,
        profile: str = "surgical_case_readiness",
        with_vitals: bool = True,
        vitals_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        valid, reason = self.gate.validate(raw_prompt)
        if not valid:
            raise ValueError(reason)

        keywords = self.gate.extract_keywords(raw_prompt)
        vitals = vitals_override or (self.probe.poll_vitals(search_keywords=keywords) if with_vitals else {})

        clamp_warnings = self.probe.check_constraints({"raw_prompt": raw_prompt, "vitals": vitals})

        system_instruction = self.contract.build_system_contract(
            profile=profile,
            vitals_snapshot=vitals,
            clamp_warnings=clamp_warnings,
        )

        vitals_formatted = (
            f"\n\n--- [CLINICAL STERILE PROCESSING & OR SCHEDULE SNAPSHOT] ---\n"
            f"{json.dumps(vitals, indent=2)}\n"
            f"------------------------------------------------------------------"
        ) if vitals else ""

        user_payload = raw_prompt.strip() + vitals_formatted

        return {
            "status": "COMPILED",
            "domain": "CLINICAL_STERILE_LOGISTICS",
            "profile": profile,
            "system_instruction": system_instruction,
            "user_prompt": user_payload,
            "user_payload": user_payload,
            "clamp_warnings": clamp_warnings,
            "vitals": vitals,
        }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sterile-supply-compiler",
        description="SterileSupplyCompiler: Clinical logistics & AAMI ST79 sterility assurance middleware."
    )
    parser.add_argument("prompt", nargs="?", default="schedule and audit surgical trays for today's arthroplasty and spinal cases", help="Clinical logistics request")
    parser.add_argument("-p", "--profile", default="surgical_case_readiness", help="Clinical deliverable profile")
    parser.add_argument("--test-overweight", action="store_true", help="Demonstrate AAMI ST79 25-lb ceiling violation rejection")
    parser.add_argument("--test-excess-cases", action="store_true", help="Demonstrate 10% emergency reserve clamp on excessive allocation")
    parser.add_argument("--json", action="store_true", help="Output compiled packet as JSON")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    compiler = SterileSupplyCompiler()

    if args.test_overweight:
        prompt_text = "reserve and schedule TRAY-SPINE-02 lumbar pedicle screw system for spinal surgery"
    elif args.test_excess_cases:
        prompt_text = "order 12 trays of Major Joint Arthroplasty Set TRAY-ORTHO-01 for today's OR"
    else:
        prompt_text = args.prompt

    try:
        compiled = compiler.compile(raw_prompt=prompt_text, profile=args.profile)
    except ValueError as err:
        print(f"[X] CLINICAL REQUEST REJECTED: {err}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(compiled, indent=2))
        return 0

    print("=" * 76)
    print("🏥 CLINICAL STERILE LOGISTICS // COMPILED COMPLIANCE CONTRACT")
    print("=" * 76)
    print(f"REQUEST             : \"{prompt_text}\"")
    print(f"PROFILE             : {compiled['profile']}")
    print(f"AAMI VIOLATIONS     : {len(compiled['vitals'].get('aami_overweight_violations', []))} detected")
    print(f"ACTIVE CLAMPS       : {len(compiled['clamp_warnings'])}")
    for w in compiled["clamp_warnings"]:
        print(f"  • {w}")
    print("-" * 76)
    print("[*] SYSTEM INSTRUCTION (MANDATING AAMI ST79 & 10% RESERVE CEILING):")
    print(compiled["system_instruction"])
    print("=" * 76)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
