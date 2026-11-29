"""
INTAKE: Universal Payload Ingestion & Intensity Slider
LOCATION: B:\PromptEngine\intake.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import traceback
from typing import Any

# Contiguous local engine bindings
try:
    from consumer_compiler import ConsumerCompiler
except ImportError:
    ConsumerCompiler = None

try:
    from audit_sink import AuditSink
except ImportError:
    AuditSink = None


# Calibrated Operating Bands (1-9 scale, 10 in reserve)
TIER_FRAMES = {
    1: {
        "name": "JOE",
        "system_frame": (
            "Take the user's everyday thought and make it clear, direct, and easy. "
            "If ambiguous, add two or three cursory questions. "
            "If baseline, run the prompt."
        ),
    },
    2: {
        "name": "TECH",
        "system_frame": (
            "You are a Systems Architect on Windows 11. Translate the user's concept into concrete OS execution. "
            "Map memory to JSON/SQLite files, triggers to event listeners, and workflows to working PowerShell "
            "or Python scripts. Enforce strict error handling and memory ceilings."
        ),
    },
    3: {
        "name": "RIG",
        "system_frame": (
            "You are an Elite Systems Diagnostics Engineer. Deconstruct high-density associative thought "
            "into precision multi-gate technical directives. Enforce bare-metal reality boundaries, "
            "zero simulated physics, strict process mortality, and low-level Win32 kernel invariants."
        ),
    },
}


def copy_to_copypad(text: str) -> bool:
    try:
        subprocess.run(["clip"], input=text, text=True, check=True)
        return True
    except Exception:
        return False


def sniff_format(payload: str) -> tuple[str, str]:
    cleaned = payload.strip()
    if not cleaned:
        return ("EMPTY", "")
    if cleaned.startswith("{") and cleaned.endswith("}"):
        try:
            parsed = json.loads(cleaned)
            extracted = parsed.get("prompt", parsed.get("text", parsed.get("body", cleaned)))
            return ("JSON", str(extracted))
        except Exception:
            return ("MALFORMED_JSON", cleaned)
    if any(marker in cleaned for marker in ("```", "# ", "## ", "<system", "<directive")):
        return ("MARKDOWN_TAGGED", cleaned)
    return ("RAW_TEXT", cleaned)


def process(raw_input: str, intensity: int = 1, sink: Any | None = None) -> dict[str, Any]:
    t0 = time.perf_counter_ns()
    format_tag, body_text = sniff_format(raw_input)
    slider_level = max(1, min(3, intensity))
    tier_config = TIER_FRAMES[slider_level]

    if ConsumerCompiler and hasattr(ConsumerCompiler, "compile") and slider_level != 1:
        # Use full gate routing for Tech/Rig
        compiled_output = ConsumerCompiler.compile(body_text)
    else:
        # Pure, lean framing for Joe Mode baseline
        compiled_output = (
            f"<system_directive>\n{tier_config['system_frame']}\n</system_directive>\n\n"
            f"<user_raw_request>\n{body_text}\n</user_raw_request>"
        )

    latency_us = int((time.perf_counter_ns() - t0) / 1000)

    envelope = {
        "status": "success",
        "ingress_format": format_tag,
        "intensity_tier": slider_level,
        "tier_name": tier_config["name"],
        "payload_bytes": len(raw_input.encode("utf-8")),
        "compile_latency_us": latency_us,
        "compiled_prompt": compiled_output,
    }

    if sink is not None and hasattr(sink, "record_event"):
        sink.record_event(envelope)

    return envelope


def main():
    print("=" * 60)
    print(r" PROMPT ENGINE: INTAKE (B:\PromptEngine\intake.py)")
    print("=" * 60)
    print("Intensity: [1] Joe (Clean)  |  [2] Tech (OS/Code)  |  [3] Rig (Precision)")
    print("-" * 60)

    try:
        tier_choice = input("Select Slider (1-3, default=1): ").strip()
        intensity = int(tier_choice) if tier_choice in ("1", "2", "3") else 1

        print("\nEnter prompt:")
        raw_prompt = input("> ").strip()

        if not raw_prompt:
            print("[!] No prompt entered.")
            return

        result = process(raw_prompt, intensity=intensity)
        compiled_text = result["compiled_prompt"]

        copy_to_copypad(compiled_text)

        print("\n" + "=" * 60)
        print(f"[{result['tier_name']} MODE COMPILED]")
        print("=" * 60)
        print(compiled_text)
        print("=" * 60)
        print("\n[+] Loaded to copy pad.")

    except Exception as e:
        print(f"\n[!] ERROR DETECTED: {e}")
        traceback.print_exc()

    finally:
        # The Freeze Barrier: guarantees the window cannot vanish on its own
        input("\n[HOLD] Press Enter to close this window...")


if __name__ == "__main__":
    main()