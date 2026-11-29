#!/usr/bin/env python3
"""
MODULE: iron_prompt_engine.compiler
PURPOSE: Input sanitation, multi-perspective constraint analysis, and system prompt compilation.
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

try:
    from .telemetry import SysStalkerTelemetry
except ImportError:
    SysStalkerTelemetry = None  # type: ignore


class SpecificationProfile(Enum):
    """Concrete deliverable profiles for downstream LLM execution."""
    DIRECT = "direct"                        # Concise, single-step execution; zero conversational framing.
    EXHAUSTIVE = "exhaustive"                # Comprehensive coverage: full component taxonomy, edge cases, failure modes.
    TECHNICAL_SPEC = "technical_spec"        # Formal engineering deliverables: code, typing, system bounds, I/O schemas.
    PROCEDURAL_AUDIT = "procedural_audit"    # Strict SOP/Cleanroom compliance: step-by-step verification and audit logging.
    ANALYTICAL = "analytical"                # Root-cause analysis, mechanical tradeoffs, and systems synthesis.

    @classmethod
    def from_str(cls, val: str) -> SpecificationProfile:
        norm = val.strip().lower().replace("-", "_").replace(" ", "_")
        for member in cls:
            if member.value == norm or member.name.lower() == norm:
                return member
        return cls.TECHNICAL_SPEC


class ReviewFocus(Enum):
    """Evaluation lenses for tuning output verification."""
    LOGIC_PRUNING = "logic_pruning"          # Eliminate redundancy, compress instruction length, maximize throughput.
    CLARITY_ENFORCEMENT = "clarity_enforce"  # Ensure unambiguous language, direct tone, and authoritative delivery.
    FAILURE_MODE_AUDIT = "failure_audit"     # Stress-test assumptions, verify error handling, and map boundary limits.
    SYSTEM_EQUILIBRIUM = "system_balance"    # Maintain balance across latency, resource cost, and structural safety.

    @classmethod
    def from_str(cls, val: str) -> ReviewFocus:
        norm = val.strip().lower().replace("-", "_").replace(" ", "_")
        for member in cls:
            if member.value == norm or member.name.lower() == norm:
                return member
        return cls.FAILURE_MODE_AUDIT


class PipelineValidationError(Exception):
    """Raised when an incoming payload fails input boundary verification."""
    pass


@dataclass
class InputValidator:
    """
    Pre-flight data hygiene gate.
    Filters out empty buffers, low-density buzzwords, and requests lacking operational verbs.
    """
    reject_buzzwords: bool = True
    enforce_action_verbs: bool = True

    BUZZWORDS: Tuple[str, ...] = (
        "synergy",
        "paradigm",
        "turnkey",
        "holistic leverage",
        "streamline",
        "best practice",
    )

    ACTION_VERBS: Tuple[str, ...] = (
        "audit", "build", "parse", "stream", "verify", "run", "limit",
        "test", "measure", "trace", "execute", "extract", "isolate",
        "why", "how", "what", "explain", "analyze", "check", "inspect", "diagnose"
    )

    def validate(self, raw_input: str) -> Tuple[bool, str]:
        cleaned = raw_input.strip()

        # Gate 0: Null / Hollow payload
        if not cleaned:
            return False, "VALIDATION_FAILED: Input payload is empty."

        # Gate 1: Buzzword / Filler check
        if self.reject_buzzwords:
            lowered = cleaned.lower()
            detected_buzzwords = [
                bw for bw in self.BUZZWORDS
                if re.search(r"\b" + re.escape(bw) + r"\b", lowered)
            ]
            if detected_buzzwords:
                return False, f"VALIDATION_FAILED: Low-density filler detected: {detected_buzzwords}."

        # Gate 2: Operational intent check
        if self.enforce_action_verbs:
            lowered = cleaned.lower()
            has_action = any(
                re.search(r"\b" + re.escape(verb) + r"\b", lowered)
                for verb in self.ACTION_VERBS
            )
            if not has_action:
                return False, "VALIDATION_FAILED: Ambiguous intent. Missing operational action verb."

        return True, "VALIDATION_PASSED: Payload verified for compilation."


@dataclass
class AnalysisWeights:
    """Calibration matrix for perspective balance during prompt assembly."""
    structural_complexity: float = 8.5
    tonal_gravity: float = 7.8
    adversarial_friction: float = 8.0

    def to_directives(self) -> List[str]:
        directives = []
        if self.structural_complexity >= 7.0:
            directives.append("Prioritize modular architecture, interface contracts, and clear failure thresholds.")
        if self.tonal_gravity >= 7.0:
            directives.append("Maintain an authoritative, direct technical tone. Eliminate polite padding and apologies.")
        if self.adversarial_friction >= 7.0:
            directives.append("Actively challenge unstated assumptions and map edge cases where this subsystem fails.")
        return directives


class ExecutionCompiler:
    """
    Five-stage compilation pipeline:
    1. Ingestion & Validation -> 2. Constraint Mapping -> 3. Contract Synthesis 
    -> 4. Profile Application -> 5. Verification Pass
    """
    def __init__(self, validator: Optional[InputValidator] = None, weights: Optional[AnalysisWeights] = None):
        self.validator = validator or InputValidator()
        self.weights = weights or AnalysisWeights()

    def compile(
        self,
        raw_prompt: str,
        profile: SpecificationProfile | str = SpecificationProfile.TECHNICAL_SPEC,
        focus: ReviewFocus | str = ReviewFocus.FAILURE_MODE_AUDIT,
        with_vitals: bool = False,
        target_drive: str = "B:\\",
        vitals_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        
        # Stage 1: Ingestion & Validation
        is_valid, reason = self.validator.validate(raw_prompt)
        if not is_valid:
            raise PipelineValidationError(reason)

        clean_prompt = raw_prompt.strip()

        prof_enum = profile if isinstance(profile, SpecificationProfile) else SpecificationProfile.from_str(profile)
        focus_enum = focus if isinstance(focus, ReviewFocus) else ReviewFocus.from_str(focus)

        # Stage 2: Telemetry Snapshot Sampling
        vitals_data: Optional[Dict[str, Any]] = None
        vitals_block = ""
        if with_vitals or vitals_override is not None:
            if vitals_override is not None:
                vitals_data = vitals_override
            elif SysStalkerTelemetry is not None:
                try:
                    sensor = SysStalkerTelemetry(target_drive=target_drive)
                    vitals_data = sensor.poll_vitals()
                except Exception as err:
                    vitals_data = {"error": f"Telemetry poll failed: {err}"}
            else:
                vitals_data = {"error": "SysStalkerTelemetry module not importable"}

            vitals_block = (
                f"\n\n--- [LIVE HARDWARE VITALS INJECTOR] ---\n"
                f"{json.dumps(vitals_data, indent=2)}\n"
                f"----------------------------------------"
            )

        telemetry_guardrail = (
            " Grounded live hardware telemetry is attached to the payload. Reference exact CPU, "
            "memory, and drive metrics directly. Never contradict or invent hardware stats."
            if vitals_data
            else ""
        )

        # Stage 3: Constraint Mapping and Contract Assembly
        directives = self.weights.to_directives()
        system_contract = (
            "You are an expert systems engineer and technical auditor. "
            "Operate under strict reality constraints. Do not simulate capabilities or invent telemetry hooks. "
            f"{' '.join(directives)} "
            f"Deliverable format: '{prof_enum.value}'. "
            "Eliminate conversational intros, transitional filler, and labeled concluding summaries."
            f"{telemetry_guardrail}"
        )

        # Stage 4 & 5: Profile Selection & Verification Focus
        focus_directives = {
            ReviewFocus.LOGIC_PRUNING: "Post-generation constraint: Minimize token overhead while retaining full logical branching.",
            ReviewFocus.CLARITY_ENFORCEMENT: "Post-generation constraint: Enforce concise, declarative technical prose.",
            ReviewFocus.FAILURE_MODE_AUDIT: "Post-generation constraint: Append a concise failure boundary evaluation covering potential breakage points.",
            ReviewFocus.SYSTEM_EQUILIBRIUM: "Post-generation constraint: Balance throughput against memory footprint and disk I/O constraints."
        }

        user_payload = clean_prompt + vitals_block if vitals_block else clean_prompt

        result: Dict[str, Any] = {
            "status": "COMPILED",
            "profile": prof_enum.value,
            "system_instruction": system_contract,
            "user_prompt": user_payload,
            "user_payload": user_payload,
            "review_directive": focus_directives[focus_enum],
        }
        if vitals_data is not None:
            result["vitals"] = vitals_data

        return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="iron-compiler",
        description="CoreExecutionPipeline: Deterministic input qualification, reality constraints, and prompt compilation."
    )
    parser.add_argument("prompt", nargs="?", default="", help="Prompt text to compile")
    parser.add_argument(
        "-p", "--profile",
        choices=[p.value for p in SpecificationProfile],
        default=SpecificationProfile.TECHNICAL_SPEC.value,
        help="Specification profile format (default: technical_spec)"
    )
    parser.add_argument(
        "-f", "--focus",
        choices=[f.value for f in ReviewFocus],
        default=ReviewFocus.FAILURE_MODE_AUDIT.value,
        help="Post-generation review focus (default: failure_audit)"
    )
    parser.add_argument("--with-vitals", action="store_true", help="Sample and inject live hardware vitals into prompt")
    parser.add_argument("--target-drive", default="B:\\", help="Target drive for disk space probe")
    parser.add_argument("--json", action="store_true", help="Output compiled job as JSON")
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
            print("\n[!] Error: No prompt supplied.")
            return 1

    compiler_inst = ExecutionCompiler()
    try:
        compiled = compiler_inst.compile(
            raw_prompt=raw_input,
            profile=args.profile,
            focus=args.focus,
            with_vitals=args.with_vitals,
            target_drive=args.target_drive,
        )
    except PipelineValidationError as err:
        print(f"[X] COMPILATION REJECTED: {err}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(compiled, indent=2))
        return 0

    print("=" * 72)
    print("[+] CORE EXECUTION PIPELINE // COMPILED SPECIFICATION")
    print("=" * 72)
    print(f"STATUS: {compiled['status']} | PROFILE: {compiled['profile']}")
    print("-" * 72)
    print("[*] SYSTEM INSTRUCTION:")
    print(compiled["system_instruction"])
    print("-" * 72)
    print("[*] USER PAYLOAD:")
    print(compiled["user_payload"])
    print("-" * 72)
    print(f"[*] REVIEW DIRECTIVE: {compiled['review_directive']}")
    print("=" * 72)
    return 0


# Default instance
compiler = ExecutionCompiler()


if __name__ == "__main__":
    raise SystemExit(main())
