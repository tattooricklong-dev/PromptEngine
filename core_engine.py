"""
core_engine.py
Polymorphic Ingress Engine for Prompts, Skills, and JSON Data.
Standard Library Only (PEP 484/526, abc, dataclasses, enum, json, re, typing).
"""
from __future__ import annotations

import sys
from pathlib import Path

# Ensure B:\PromptEngine boundary and sys.path invariant before local imports
ROOT_ENGINE = Path(r"B:\PromptEngine")
if ROOT_ENGINE.exists() and str(ROOT_ENGINE) not in sys.path:
    sys.path.insert(0, str(ROOT_ENGINE))

from anchor_guard import lock_execution_anchor, poll_telemetry_envelope

# Lock runtime working directory to physical drive root
ACTIVE_ANCHOR = lock_execution_anchor()

from dataclasses import dataclass
from enum import Enum, IntEnum
import json
import logging
import re
from typing import Any, Dict, Generic, List, Protocol, TypeVar

# --- Exit Codes ---
class ExitCode(IntEnum):
    SUCCESS = 0
    VALIDATION_FAILURE = 1
    TRANSFORM_ERROR = 2
    RESOURCE_LIMIT = 3
    INTERRUPTED = 130


# --- Pipeline State ---
class TargetKind(Enum):
    PROMPT = "prompt"
    SKILL = "skill"
    JSON_SCHEMA = "json_schema"


T_In = TypeVar("T_In")
T_Out = TypeVar("T_Out")


class PipelineValidationError(Exception):
    """Raised when an inbound payload violates defensive boundary checks."""
    pass


class PipelineTransformError(Exception):
    """Raised when parsing or structural projection fails."""
    pass


# --- Engine Boundary Protocol ---
class EngineTransformer(Protocol[T_In, T_Out]):
    def preflight(self, payload: T_In) -> None:
        ...

    def compile(self, payload: T_In) -> T_Out:
        ...


# --- Output Data Models ---
@dataclass(frozen=True)
class PromptArtifact:
    tier: str
    body: str
    char_count: int


@dataclass(frozen=True)
class SkillArtifact:
    name: str
    description: str
    instructions: str
    declared_tools: List[str]


@dataclass(frozen=True)
class JsonArtifact:
    raw_keys: List[str]
    payload: Dict[str, Any]


# --- Target Compilers ---
class PromptCompiler:
    MAX_CHARS = 16_384
    CONTROL_REGEX = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")

    def __init__(self, tier: str = "rig") -> None:
        self.tier = tier

    def preflight(self, payload: str) -> None:
        if not payload or not payload.strip():
            raise PipelineValidationError("Prompt payload cannot be empty.")
        if len(payload) > self.MAX_CHARS:
            raise PipelineValidationError(f"Payload length exceeds {self.MAX_CHARS} chars.")
        if self.CONTROL_REGEX.search(payload):
            raise PipelineValidationError("Payload contains illegal control characters.")

    def compile(self, payload: str) -> PromptArtifact:
        self.preflight(payload)
        cleaned = payload if self.tier == "rig" else " ".join(payload.split())
        return PromptArtifact(tier=self.tier, body=cleaned, char_count=len(cleaned))


class SkillCompiler:
    REQUIRED_FIELDS = {"name", "description", "instructions"}

    def preflight(self, payload: str) -> None:
        if not payload.strip():
            raise PipelineValidationError("Skill specification payload cannot be empty.")

    def compile(self, payload: str) -> SkillArtifact:
        self.preflight(payload)
        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise PipelineTransformError("Skill manifest is not valid JSON.") from exc

        if not isinstance(data, dict):
            raise PipelineValidationError("Skill manifest must evaluate to a JSON object.")

        missing = self.REQUIRED_FIELDS - set(data.keys())
        if missing:
            raise PipelineValidationError(f"Skill manifest missing required fields: {sorted(missing)}")

        return SkillArtifact(
            name=str(data["name"]),
            description=str(data["description"]),
            instructions=str(data["instructions"]),
            declared_tools=list(data.get("tools", [])),
        )


class JsonCompiler:
    def preflight(self, payload: str) -> None:
        if not payload.strip():
            raise PipelineValidationError("JSON payload cannot be empty.")

    def compile(self, payload: str) -> JsonArtifact:
        self.preflight(payload)
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise PipelineTransformError(f"Malformed JSON: {exc.msg} at line {exc.lineno}") from exc

        if not isinstance(parsed, dict):
            raise PipelineValidationError("Root JSON entity must be an object.")

        return JsonArtifact(raw_keys=list(parsed.keys()), payload=parsed)


# --- Universal Pipeline Runner ---
class EngineDispatcher:
    def __init__(self, logger: logging.Logger | None = None) -> None:
        self.logger = logger or logging.getLogger("EngineDispatcher")

    def run(self, compiler: EngineTransformer[T_In, T_Out], payload: T_In) -> T_Out:
        try:
            artifact = compiler.compile(payload)
            self.logger.info("Compiled successfully: %s", type(artifact).__name__)
            return artifact
        except (PipelineValidationError, PipelineTransformError) as err:
            self.logger.error("Processing halted: %s", str(err))
            raise


# --- Test Rig ---
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")
    dispatcher = EngineDispatcher()

    # 1. Prompt Run
    prompt_runner = PromptCompiler(tier="tech")
    res_prompt = dispatcher.run(prompt_runner, "Format output as markdown table.")
    print("PROMPT:", res_prompt)

    # 2. Skill Run
    skill_runner = SkillCompiler()
    sample_skill = json.dumps({
        "name": "system-auditor",
        "description": "Performs AST audits on incoming Python modules.",
        "instructions": "Parse sys.modules, inspect imports against stdlib allowlist.",
        "tools": ["ast", "sys"]
    })
    res_skill = dispatcher.run(skill_runner, sample_skill)
    print("SKILL:", res_skill.name, "-> Tools:", res_skill.declared_tools)

    # 3. Arbitrary JSON Run
    json_runner = JsonCompiler()
    res_json = dispatcher.run(json_runner, '{"schema_version": "2020-12", "strict": true}')
    print("JSON KEYS:", res_json.raw_keys)