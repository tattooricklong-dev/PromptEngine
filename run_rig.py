#!/usr/bin/env python3
"""
TRACK 1 & TRACK 2 UNIFIED DRIVER (run_rig.py)
PURPOSE: Interactive & direct entrypoint for compiling grounded engineering prompts
         or consumer-facing frontier prompts, with native Windows clipboard delivery.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from typing import Any, Dict

from consumer_compiler import ConsumerCompiler
from CoreExecutionPipeline import (
    ExecutionCompiler,
    PipelineValidationError,
    ReviewFocus,
    SpecificationProfile,
)
from Direct_LLM_Inference_Client import ModelInferenceClient


def copy_to_clipboard(text: str) -> bool:
    """Zero-dependency clipboard copy using Windows clip.exe."""
    try:
        proc = subprocess.Popen(["clip.exe"], stdin=subprocess.PIPE, close_fds=True)
        proc.communicate(input=text.encode("utf-8"))
        return proc.returncode == 0
    except Exception:
        return False


def _stream_printer(token: str) -> None:
    """Strictly typed callback returning None for streaming tokens."""
    sys.stdout.write(token)
    sys.stdout.flush()


def get_multiline_input() -> str:
    """Collects multi-line input from stdin until EOF or double newline."""
    print("[*] Enter prompt payload (Press Ctrl+Z then Enter on Windows to submit):")
    lines: list[str] = []
    try:
        for line in sys.stdin:
            lines.append(line)
    except KeyboardInterrupt:
        print("\n[!] Input cancelled.", file=sys.stderr)
        sys.exit(130)
    return "".join(lines).strip()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_rig",
        description="PromptEngine: Unified Bare-Metal & Consumer Driver"
    )
    parser.add_argument("prompt", nargs="?", default="", help="Inline prompt string")
    parser.add_argument(
        "-m", "--mode",
        choices=["rig", "joe"],
        default="rig",
        help="Compilation mode: 'rig' (bare-metal engineering) or 'joe' (consumer amplifier)"
    )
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
        help="Review lens (default: failure_audit)"
    )
    parser.add_argument(
        "--no-vitals",
        action="store_true",
        help="Disable automatic live telemetry sampling"
    )
    parser.add_argument(
        "--dispatch",
        action="store_true",
        help="Immediately send compiled payload to local inference server"
    )
    parser.add_argument(
        "--model",
        default="llama3",
        help="Model identifier for direct inference dispatch (default: llama3)"
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output raw compiled JSON packet only"
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    # Determine prompt source
    raw_prompt = args.prompt.strip()
    if not raw_prompt:
        if not sys.stdin.isatty():
            raw_prompt = sys.stdin.read().strip()
        else:
            raw_prompt = get_multiline_input()

    if not raw_prompt:
        print("[!] Aborted: Empty prompt buffer.", file=sys.stderr)
        return 1

    # Branch: Normal Joe / Consumer Mode
    if args.mode == "joe":
        final_prompt = ConsumerCompiler.compile(raw_prompt)
        copied = copy_to_clipboard(final_prompt)

        print("\n" + "=" * 78)
        print("[*] NORMAL JOE // COMPILED FRONTIER PROMPT")
        print("=" * 78)
        print(final_prompt)
        print("=" * 78)
        if copied:
            print("\n[+] COPIED TO CLIPBOARD: Press Ctrl+V in your AI window.")
        print("")
        return 0

    # Branch: Rick Long Absolute Mode (Track 1)
    compiler = ExecutionCompiler()
    try:
        compiled: Dict[str, Any] = compiler.compile(
            raw_prompt=raw_prompt,
            profile=args.profile,
            focus=args.focus,
            with_vitals=not args.no_vitals,
        )
    except PipelineValidationError as err:
        print(f"[X] COMPILATION REJECTED: {err}", file=sys.stderr)
        return 2

    # Stage 2: Output / Dispatch
    if args.json:
        sys.stdout.write(json.dumps(compiled, indent=2) + "\n")
        return 0

    if args.dispatch:
        print("\n[*] Dispatching to local inference client...")
        client = ModelInferenceClient(model=args.model, stream=True)
        if not client.is_endpoint_healthy():
            print("[!] Inference endpoint offline. Printing compiled packet instead.\n", file=sys.stderr)
        else:
            print(f"[*] Streaming tokens ({args.model}):\n")
            client.dispatch(
                compiled,
                temperature=0.15,
                execute=True,
                stream_callback=_stream_printer,
            )
            print("\n")
            return 0

    # Format the full hardened prompt ready for pasting
    clipboard_payload = (
        f"{compiled['system_instruction']}\n\n"
        f"{compiled['user_payload']}\n\n"
        f"{compiled['review_directive']}"
    )

    copied = copy_to_clipboard(clipboard_payload)

    # Console display for manual capture
    print("\n" + "=" * 78)
    print(f"[*] PROMPT RIG // COMPILED PACKET [{compiled['profile'].upper()}]")
    print("=" * 78)
    print("--- [SYSTEM INSTRUCTION] ---")
    print(compiled["system_instruction"])
    print("\n--- [USER PAYLOAD + TELEMETRY] ---")
    print(compiled["user_payload"])
    print("\n--- [POST-GEN REVIEW DIRECTIVE] ---")
    print(compiled["review_directive"])
    print("=" * 78)

    if copied:
        print("\n[+] COPIED TO CLIPBOARD: Press Ctrl+V in any AI chat to paste.")
    print("")

    return 0


if __name__ == "__main__":
    sys.exit(main())