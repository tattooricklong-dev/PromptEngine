"""
storage_manager.py
Enforces storage invariants for prompts, skills, and JSON specifications.
Standard Library Only: os, sys, json, pathlib, logging, typing, enum.
"""

from __future__ import annotations
from dataclasses import dataclass
from enum import Enum, IntEnum
import json
import logging
from pathlib import Path
import re
import sys
from typing import Any, Dict, Iterator, List, Optional


class ExitCode(IntEnum):
    SUCCESS = 0
    VALIDATION_FAILURE = 1
    TRANSFORM_ERROR = 2
    RESOURCE_LIMIT = 3
    INTERRUPTED = 130


class StorageTier(Enum):
    JOE = "joe"
    TECH = "tech"
    RIG = "rig"


class StorageValidationError(Exception):
    """Raised when path boundary, filename, or schema constraints are breached."""
    pass


class StorageIOError(Exception):
    """Raised when an atomic write or stream operation encounters OS failure."""
    pass


SAFE_FILENAME_REGEX = re.compile(r"^[a-zA-Z0-9_\-]+$")


@dataclass(frozen=True)
class StoragePaths:
    root: Path
    prompts_dir: Path
    skills_manifest_dir: Path
    specs_dir: Path
    joe_file: Path
    tech_file: Path
    rig_file: Path
    specs_file: Path


class StorageEngine:
    """Manages strictly typed file operations over B:\\PromptEngine\\storage."""

    def __init__(self, root_path: str | Path, logger: Optional[logging.Logger] = None) -> None:
        self.logger = logger or logging.getLogger("StorageEngine")
        self.paths = self._initialize_paths(Path(root_path).resolve())
        self._ensure_layout()

    def _initialize_paths(self, root: Path) -> StoragePaths:
        prompts = root / "prompts"
        skills = root / "skills" / "manifests"
        specs = root / "json_specs"
        return StoragePaths(
            root=root,
            prompts_dir=prompts,
            skills_manifest_dir=skills,
            specs_dir=specs,
            joe_file=prompts / "joe" / "prompts_joe.jsonl",
            tech_file=prompts / "tech" / "prompts_tech.jsonl",
            rig_file=prompts / "rig" / "prompts_rig.jsonl",
            specs_file=specs / "specs.jsonl",
        )

    def _ensure_layout(self) -> None:
        """Verifies or constructs the required directory skeleton."""
        try:
            self.paths.joe_file.parent.mkdir(parents=True, exist_ok=True)
            self.paths.tech_file.parent.mkdir(parents=True, exist_ok=True)
            self.paths.rig_file.parent.mkdir(parents=True, exist_ok=True)
            self.paths.skills_manifest_dir.mkdir(parents=True, exist_ok=True)
            self.paths.specs_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.logger.error("Failed to initialize storage layout: %s", exc)
            sys.exit(ExitCode.VALIDATION_FAILURE)

    def append_prompt(self, tier: StorageTier, payload: Dict[str, Any]) -> None:
        """Appends a single JSON payload to the corresponding tier's .jsonl log."""
        target_file = {
            StorageTier.JOE: self.paths.joe_file,
            StorageTier.TECH: self.paths.tech_file,
            StorageTier.RIG: self.paths.rig_file,
        }[tier]

        serialized = json.dumps(payload, ensure_ascii=False)
        try:
            with target_file.open("a", encoding="utf-8") as stream:
                stream.write(serialized + "\n")
            self.logger.info("Appended to %s: %d bytes", tier.value, len(serialized))
        except OSError as exc:
            raise StorageIOError(f"I/O error writing to {target_file}: {exc}") from exc

    def write_skill_manifest(self, skill_name: str, manifest: Dict[str, Any]) -> Path:
        """Writes a skill manifest atomically using write-and-replace."""
        if not SAFE_FILENAME_REGEX.match(skill_name):
            raise StorageValidationError(
                f"Invalid skill name '{skill_name}'. Must match ^[a-zA-Z0-9_-]+$"
            )

        destination = self.paths.skills_manifest_dir / f"{skill_name}.json"
        temp_destination = destination.with_suffix(".json.tmp")

        try:
            with temp_destination.open("w", encoding="utf-8") as stream:
                json.dump(manifest, stream, indent=2, ensure_ascii=False)
            temp_destination.replace(destination)
            self.logger.info("Saved skill manifest: %s", destination.name)
            return destination
        except OSError as exc:
            if temp_destination.exists():
                temp_destination.unlink(missing_ok=True)
            raise StorageIOError(f"Failed atomic write for skill {skill_name}: {exc}") from exc

    def stream_jsonl(self, file_path: Path) -> Iterator[Dict[str, Any]]:
        """O(1) memory iteration over a JSONL file. Skips corrupt lines with a warning."""
        if not file_path.exists():
            return

        with file_path.open("r", encoding="utf-8") as stream:
            for line_no, line in enumerate(stream, start=1):
                clean_line = line.strip()
                if not clean_line:
                    continue
                try:
                    yield json.loads(clean_line)
                except json.JSONDecodeError as exc:
                    self.logger.warning(
                        "Corrupt line %d in %s: %s", line_no, file_path.name, exc.msg
                    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")

    # Local sandbox verification
    engine = StorageEngine("./PromptEngine_sandbox")

    # 1. Test Rig Append
    engine.append_prompt(
        StorageTier.RIG,
        {"tier": "rig", "command": "AUDIT", "target": "sys.modules", "raw": True},
    )

    # 2. Test Atomic Skill Write
    engine.write_skill_manifest(
        "ast-validator",
        {
            "name": "ast-validator",
            "version": "1.0.0",
            "entrypoint": "sys_auditor.py",
            "constraints": {"stdlib_only": True},
        },
    )

    # 3. Read stream check
    for item in engine.stream_jsonl(engine.paths.rig_file):
        print("STREAM RECORD:", item)