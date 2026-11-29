#!/usr/bin/env python3
"""
prompt_ingress.py
Triad Ingress Validation & Transformation Dispatcher with Interactive CLI.
Standard Library Only (argparse, dataclasses, enum, logging, re, subprocess, sys).
"""

from __future__ import annotations
import argparse
from dataclasses import dataclass, field
from enum import Enum, IntEnum
import logging
import re
import subprocess
import sys
from typing import Any, Callable, Dict, Final, Optional

class ExitCode(IntEnum):
    SUCCESS = 0
    VALIDATION_FAILURE = 1
    TRANSFORM_ERROR = 2
    RESOURCE_LIMIT = 3
    INTERRUPTED = 130

class IngressTier(Enum):
    JOE = "joe"
    TECH = "tech"
    RIG = "rig"

MAX_RAW_LENGTH: Final[int] = 16_384
CONTROL_CHAR_REGEX: Final[re.Pattern[str]] = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")

class IngressValidationError(Exception):
    pass

class IngressTransformError(Exception):
    pass

@dataclass(frozen=True)
class IngressPayload:
    tier: IngressTier
    raw_prompt: str
    metadata: Dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class CompiledPrompt:
    tier: IngressTier
    system_frame: str
    compiled_body: str
    char_count: int
    is_passthrough: bool

class IngressRouter:
    def __init__(self, logger: Optional[logging.Logger] = None) -> None:
        self.logger = logger or logging.getLogger("PromptEngine.Ingress")
        self._dispatch_map: Dict[
            IngressTier, Callable[[str, Dict[str, Any]], CompiledPrompt]
        ] = {
            IngressTier.JOE: self._transform_joe,
            IngressTier.TECH: self._transform_tech,
            IngressTier.RIG: self._passthrough_rig,
        }

    def process(self, payload: IngressPayload) -> CompiledPrompt:
        self._preflight_check(payload.raw_prompt)
        transform_fn = self._dispatch_map.get(payload.tier)
        if not transform_fn:
            raise IngressValidationError(f"Invalid tier target: {payload.tier}")

        try:
            return transform_fn(payload.raw_prompt, payload.metadata)
        except Exception as exc:
            if isinstance(exc, IngressValidationError):
                raise
            raise IngressTransformError(f"Failed to process tier {payload.tier.value}") from exc

    def _preflight_check(self, raw_text: str) -> None:
        if not raw_text or not raw_text.strip():
            raise IngressValidationError("Prompt payload cannot be empty.")
        if len(raw_text) > MAX_RAW_LENGTH:
            raise IngressValidationError(f"Payload length exceeds maximum limit {MAX_RAW_LENGTH}.")
        if CONTROL_CHAR_REGEX.search(raw_text):
            raise IngressValidationError("Payload contains illegal ASCII control characters.")

    def _transform_joe(self, raw: str, meta: Dict[str, Any]) -> CompiledPrompt:
        sanitized = " ".join(raw.split())
        system_frame = (
            "You are a direct, grounded assistant. Answer accurately, concisely, "
            "and eliminate conversational padding or ungrounded assumptions."
        )
        return CompiledPrompt(
            tier=IngressTier.JOE,
            system_frame=system_frame,
            compiled_body=sanitized,
            char_count=len(sanitized),
            is_passthrough=False,
        )

    def _transform_tech(self, raw: str, meta: Dict[str, Any]) -> CompiledPrompt:
        sanitized = raw.strip()
        system_frame = (
            "You are a Systems Architect on Windows 11. Translate the user's concept into concrete "
            "operating system execution. Map memory to JSON/SQLite files, triggers to event listeners, "
            "and workflows to working PowerShell or Python scripts. Enforce strict error handling "
            "and memory ceilings."
        )
        return CompiledPrompt(
            tier=IngressTier.TECH,
            system_frame=system_frame,
            compiled_body=sanitized,
            char_count=len(sanitized),
            is_passthrough=False,
        )

    def _passthrough_rig(self, raw: str, meta: Dict[str, Any]) -> CompiledPrompt:
        return CompiledPrompt(
            tier=IngressTier.RIG,
            system_frame="",
            compiled_body=raw,
            char_count=len(raw),
            is_passthrough=True,
        )


def copy_to_clipboard(text: str) -> None:
    process = subprocess.Popen(
        ["powershell", "-NoProfile", "-Command", "Set-Clipboard"],
        stdin=subprocess.PIPE,
        text=True,
    )
    process.communicate(input=text)


def main() -> None:
    parser = argparse.ArgumentParser(description="PromptEngine Ingress Interactive CLI")
    parser.add_argument(
        "--tier",
        choices=["joe", "tech", "rig"],
        default="tech",
        help="Select active ingress tier (joe, tech, rig)"
    )
    args = parser.parse_args()
    tier = IngressTier(args.tier)
    router = IngressRouter()

    banners = {
        IngressTier.JOE: ("NORMAL JOE: AI PROMPT AMPLIFIER", "What do you need help with? "),
        IngressTier.TECH: ("PROMPT ENGINE: TECH MODE (SYSTEMS BRIDGE)", "Enter technical architecture concept: "),
        IngressTier.RIG: ("PROMPT ENGINE // ABSOLUTE RIG", "Enter raw payload: "),
    }
    title, prompt_label = banners[tier]

    print("\n" + "=" * 58)
    print(f"   {title}")
    print("=" * 58)
    print("Type your input and press Enter. Output copies to clipboard.")
    print("Press Ctrl+C at any time to exit.\n")

    while True:
        try:
            user_input = input(prompt_label).strip()
            if not user_input:
                continue

            payload = IngressPayload(tier=tier, raw_prompt=user_input)
            result = router.process(payload)

            if result.system_frame:
                compiled_text = f"{result.system_frame}\n\n[USER TASK]\n{result.compiled_body}"
            else:
                compiled_text = result.compiled_body

            copy_to_clipboard(compiled_text)
            print(f"\n[+] SUCCESS: Compiled payload ({len(compiled_text)} chars) copied to clipboard!")
            print(f"[+] Ready to paste (Ctrl+V) into your AI session.\n")
            print("-" * 58 + "\n")

        except KeyboardInterrupt:
            print("\n[*] Exiting ingress session cleanly.")
            sys.exit(ExitCode.SUCCESS)
        except IngressValidationError as err:
            print(f"\n[-] VALIDATION ERROR: {err}\n")
        except IngressTransformError as err:
            print(f"\n[-] TRANSFORM ERROR: {err}\n")


if __name__ == "__main__":
    main()