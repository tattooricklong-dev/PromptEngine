#!/usr/bin/env python3
"""
MODULE: iron_prompt_engine.runner
ROLE: End-to-end integration harness tying together Compiler, Telemetry, and Transport.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Optional

from .compiler import ExecutionCompiler, InputValidator, ReviewFocus, SpecificationProfile
from .client import ModelInferenceClient


def run_pipeline(
    raw_prompt: str = "Audit disk I/O bottlenecks when SysStalker2 writes telemetry to drive B.",
    target_drive: str = "B:\\",
    profile: str = "technical_spec",
    focus: str = "failure_audit",
    temperature: float = 0.15,
    execute_live: bool = False,
) -> dict:
    compiler = ExecutionCompiler(validator=InputValidator())
    compiled_job = compiler.compile(
        raw_prompt=raw_prompt,
        profile=profile,
        focus=focus,
        with_vitals=True,
        target_drive=target_drive,
    )

    client = ModelInferenceClient()
    final_call = client.dispatch(compiled_job, temperature=temperature, execute=execute_live)

    return {
        "status": "TRIAD_PIPELINE_COMPLETE",
        "compiled_job": compiled_job,
        "vitals": compiled_job.get("vitals", {}),
        "inference_dispatch": final_call,
    }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="iron-triad",
        description="Iron Prompt Engine: Unified Triad Harness (Compiler + Telemetry + Transport)"
    )
    parser.add_argument("prompt", nargs="?", default="Audit GPU VRAM headroom and SATA disk write latency on drive B", help="Prompt text")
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
    parser.add_argument("--live", action="store_true", help="Send live request to Llama 3 via local Ollama")
    parser.add_argument("--temperature", type=float, default=0.15, help="Sampling temperature")
    args = parser.parse_args(argv)

    result = run_pipeline(
        raw_prompt=args.prompt,
        profile=args.profile,
        focus=args.focus,
        execute_live=args.live,
        temperature=args.temperature,
    )
    print("=" * 72)
    print("[+] IRON PROMPT ENGINE // TRIAD INTEGRATION RUN")
    print("=" * 72)
    print(f"STATUS              : {result['status']}")
    print(f"DISPATCH STATE      : {result['inference_dispatch']['state']}")
    print(f"TARGET ENDPOINT     : {result['inference_dispatch']['target_endpoint']}")
    print("-" * 72)
    print("[*] COMPILED SYSTEM CONTRACT:")
    print(result["compiled_job"]["system_instruction"])
    print("-" * 72)
    print("[*] PAYLOAD + TELEMETRY:")
    print(result["compiled_job"]["user_prompt"])
    print("-" * 72)
    print(f"[*] REVIEW DIRECTIVE: {result['compiled_job']['review_directive']}")
    print("=" * 72)

    if args.live:
        print("\n[+] LLAMA 3 INFERENCE RESPONSE:")
        print("-" * 72)
        print(result["inference_dispatch"].get("response", "No response returned."))
        print("=" * 72)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
