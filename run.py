#!/usr/bin/env python3
"""
PromptEngine Universal Runner
Binds Joe Mode, Tech Mode, and Rig Mode (with live SysStalker vitals).
Loads directly to copy pad via Windows clip.exe.
"""

from __future__ import annotations

import json
import msvcrt
import subprocess
import sys

from Compiler import AnalysisMode, ConstraintFocus, PromptEngine
from consumer_compiler import ConsumerCompiler


def copy_to_copypad(text: str) -> None:
    try:
        subprocess.run(["clip"], input=text, text=True, check=True)
    except Exception:
        pass


def compile_prompt(raw_text: str, intensity: int = 1) -> str:
    # 1. Position 1: Joe Mode (Clean Human Baseline)
    if intensity == 1:
        frame = (
            "Take the user's everyday thought and make it clear, direct, and easy. "
            "If ambiguous, add two or three cursory questions. "
            "If baseline, run the prompt."
        )
        return (
            f"<system_directive>\n{frame}\n</system_directive>\n\n"
            f"<user_raw_request>\n{raw_text}\n</user_raw_request>"
        )

    # 2. Position 2: Tech Mode (Operational / OS / Scripts)
    elif intensity == 2:
        engine = PromptEngine()
        job = engine.compile(
            raw_input=raw_text,
            mode=AnalysisMode.TECHNICAL,
            focus=ConstraintFocus.ACTIONABLE_REMEDIATION,
            with_vitals=False,
        )
        return f"<system_directive>\n{job['system_instruction']}\n</system_directive>\n\n<user_raw_request>\n{job['user_prompt']}\n</user_raw_request>"

    # 3. Position 3: Rig Mode (High-Density Hardware Grounding + Live SysStalker Vitals)
    elif intensity == 3:
        engine = PromptEngine()
        job = engine.compile(
            raw_input=raw_text,
            mode=AnalysisMode.DIAGNOSTIC,
            focus=ConstraintFocus.HARDWARE_GROUNDING,
            with_vitals=True,
        )
        return f"<system_directive>\n{job['system_instruction']}\n</system_directive>\n\n<user_raw_request>\n{job['user_prompt']}\n</user_raw_request>"

    return raw_text


def main():
    print("=" * 64)
    print(" PROMPT ENGINE // BARE-METAL RUNNER")
    print("=" * 64)
    print(" [1] Joe  (Clean Baseline: Direct & Easy)")
    print(" [2] Tech (Operational: OS Primitives & Working Scripts)")
    print(" [3] Rig  (Diagnostic: Hardware Grounding + Live Vitals)")
    print("-" * 64)

    choice = input("Select Slider Intensity [1-3, default=1]: ").strip()
    intensity = int(choice) if choice in ("1", "2", "3") else 1

    print("\nEnter your prompt (Press Enter when done):")
    raw_input_text = input("> ").strip()

    if not raw_input_text:
        print("[!] Empty prompt buffer. Exiting.")
        return

    # Compile through the chosen dial
    compiled = compile_prompt(raw_input_text, intensity=intensity)

    # Push to Windows copy pad
    copy_to_copypad(compiled)

    # Display on screen
    print("\n" + "=" * 64)
    print(compiled)
    print("=" * 64)
    print("\n[+] Loaded to copy pad. Tap any key to close window...")

    # Freeze on screen until physical keystroke
    msvcrt.getch()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"\n[!] ERROR: {e}")
        input("\nPress Enter to exit...")