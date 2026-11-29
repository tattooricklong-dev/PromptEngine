#!/usr/bin/env python3
r"""
CLI ENTRYPOINT: Polymorphic App Launcher with Tiered Ingress & Sink Streaming
LOCATION: B:\PromptEngine\app.py
"""
import argparse
import json
import signal
import sys
import time
from pathlib import Path
from typing import Any, Final, Optional

# Enforce physical engine boundary and sys.path invariant before local imports
ROOT_ENGINE: Final[Path] = Path(r"B:\PromptEngine")
if ROOT_ENGINE.exists() and str(ROOT_ENGINE) not in sys.path:
    sys.path.insert(0, str(ROOT_ENGINE))

from anchor_guard import lock_execution_anchor
from engine import TelemetryManifestEngine
from sink import TelemetryDiskSink
from core_engine import EngineDispatcher, PromptCompiler, SkillCompiler, JsonCompiler

# Lock runtime working directory to physical drive root
ACTIVE_ANCHOR: Final[Path] = lock_execution_anchor()

# Standard Exit Code Contract
EXIT_SUCCESS: Final[int] = 0
EXIT_VALIDATION_FAILURE: Final[int] = 1
EXIT_TRANSFORM_ERROR: Final[int] = 2
EXIT_RESOURCE_LIMIT: Final[int] = 3
EXIT_INTERRUPTED: Final[int] = 130

# Global reference for clean signal dispatch
active_sink: Optional[TelemetryDiskSink] = None


def _clean_signal_handler(signum: int, frame: Any) -> None:
    """Catches SIGINT (Ctrl+C) and SIGTERM to guarantee worker flush before exit."""
    global active_sink
    if active_sink is not None:
        active_sink.shutdown()
    sys.exit(EXIT_INTERRUPTED)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PromptEngine Multi-Tier Polymorphic Runtime")
    parser.add_argument(
        "--mode",
        choices=["joe", "tech", "rig"],
        default="tech",
        help="Intake translation profile: joe (scaffold), tech (systems bridge), rig (shock absorber)"
    )
    parser.add_argument(
        "--target",
        choices=["prompt", "skill", "json"],
        default="prompt",
        help="Ingress payload target: prompt (raw text), skill (JSON manifest), json (structural schema)"
    )
    parser.add_argument(
        "--stream-jsonl",
        nargs="?",
        const=str(ROOT_ENGINE / "telemetry_stream.jsonl"),
        default=None,
        help="Enable asynchronous streaming to disk."
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Launch the GUI interface"
    )
    return parser


def main() -> int:
    global active_sink
    parser = build_parser()
    args = parser.parse_args()

    # Trap termination signals
    signal.signal(signal.SIGINT, _clean_signal_handler)
    signal.signal(signal.SIGTERM, _clean_signal_handler)

    sink: Optional[TelemetryDiskSink] = None

    try:
        if args.stream_jsonl:
            sink_path = Path(args.stream_jsonl)
            sink = TelemetryDiskSink(
                target_path=sink_path,
                max_queue_size=10000,
                flush_interval_sec=2.0,
                batch_size=50,
                max_file_bytes=50 * 1024 * 1024
            )
            active_sink = sink

        engine = TelemetryManifestEngine(stream_sink=sink)
        dispatcher = EngineDispatcher()

        # Select compiler based on target payload type and mode tier
        if args.target == "prompt":
            compiler = PromptCompiler(tier=args.mode)
            payload = f"Operational test payload for tier [{args.mode}] target [prompt]."
        elif args.target == "skill":
            compiler = SkillCompiler()
            payload = json.dumps({
                "name": f"tier-{args.mode}-auditor",
                "description": f"Validates skill ingress under tier {args.mode}.",
                "instructions": "Execute preflight checks, verify AST imports, enforce strict boundaries.",
                "tools": ["ast", "json", "sys"]
            })
        elif args.target == "json":
            compiler = JsonCompiler()
            payload = json.dumps({
                "schema_version": "2020-12",
                "tier": args.mode,
                "target": "json",
                "strict": True
            })
        else:
            raise ValueError(f"Unknown target: {args.target}")

        if args.gui:
            pass
        else:
            # Execute single-pass validation and compilation test across the target
            engine.emit_pulse()
            artifact = dispatcher.run(compiler, payload)
            sys.stdout.write(f"[SUCCESS]: Compiled [{args.target.upper}] under tier [{args.mode.upper}] -> {artifact}\n")

        return EXIT_SUCCESS

    except KeyboardInterrupt:
        return EXIT_INTERRUPTED
    except MemoryError as exc:
        sys.stderr.write(f'{{"status": "RESOURCE_LIMIT", "error": "{str(exc)}"}}\n')
        return EXIT_RESOURCE_LIMIT
    except (OSError, ValueError, TypeError) as exc:
        sys.stderr.write(f'{{"status": "TRANSFORM_ERROR", "error": "{str(exc)}"}}\n')
        return EXIT_TRANSFORM_ERROR
    finally:
        if sink is not None:
            sink.shutdown()


if __name__ == "__main__":
    sys.exit(main())