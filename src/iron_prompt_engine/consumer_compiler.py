"""
Consumer Prompt Compiler ("Normal Joe" Engine) - Enterprise Edition
- Validated external declarative schema loading (rules.d/)
- Fail-closed atomic container swap (RulesetState)
- Fixed-point recursive XML tag sanitization
- Zero external dependencies
- Embedded tamper-evident audit logging
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from typing import Any

DEFAULT_PARTS_LEDGER_DB = Path(r"B:\PromptEngine\parts_ledger.db")

if sys.version_info >= (3, 9):
    from importlib.resources import files
else:
    from importlib_resources import files


def get_bundled_rules_path() -> Path:
    """Dynamically resolves bundled package rule definitions."""
    try:
        traversable = files("iron_prompt_engine").joinpath("rules.d", "core_rules.json")
        path_candidate = Path(str(traversable))
        if path_candidate.is_file():
            return path_candidate
    except Exception:
        pass

    # Source checkout / editable fallback
    pkg_dir = Path(__file__).resolve().parent
    local_candidate = pkg_dir / "rules.d" / "core_rules.json"
    if local_candidate.is_file():
        return local_candidate

    # CWD fallback
    cwd_candidate = Path.cwd() / "rules.d" / "core_rules.json"
    if cwd_candidate.is_file():
        return cwd_candidate

    raise FileNotFoundError("Unable to locate core_rules.json via importlib or filesystem paths.")


try:
    from .audit_sink import AuditSink
except ImportError:
    from audit_sink import AuditSink


class DomainCategory(Enum):
    ADMIN_DISPUTE = "ADMIN_DISPUTE"
    REPAIR_TECHNICAL = "REPAIR_TECHNICAL"
    CORRESPONDENCE = "CORRESPONDENCE"
    LEARNING_EXPLAIN = "LEARNING_EXPLAIN"
    PLANNING_DECISION = "PLANNING_DECISION"
    GENERAL = "GENERAL"


@dataclass(frozen=True)
class DomainScaffold:
    role: str
    output_contract: str
    verification_focus: str


@dataclass(frozen=True)
class RulesetState:
    """Immutable snapshot of the engine's compiled execution graph."""
    scaffolds: dict[DomainCategory, DomainScaffold]
    priority_gates: list[tuple[str, DomainCategory, re.Pattern[str]]]
    scored_matrix: list[tuple[DomainCategory, re.Pattern[str]]]
    version: str
    loaded_at_ns: int


class SchemaValidationError(Exception):
    """Raised when an external rule schema fails deterministic structural validation."""


class ConsumerCompiler:
    """Enterprise Prompt Compiler governed by declarative schemas and tamper-evident audit streams."""

    _state: RulesetState | None = None
    _audit_sink: AuditSink | None = None
    _rules_path: Path | None = None

    # Synthetic canary inputs used to dry-run validate candidate schemas before atomic pointer swap
    _CANARY_PAYLOADS = [
        ("I need to dispute my security deposit refund with my landlord", DomainCategory.ADMIN_DISPUTE),
        ("Should I buy or lease a vehicle for business use?", DomainCategory.PLANNING_DECISION),
        ("Draft an email to my manager regarding project milestone updates", DomainCategory.CORRESPONDENCE),
        ("Troubleshoot why the engine circuit breaker keeps tripping", DomainCategory.REPAIR_TECHNICAL),
        ("Quick random baseline question 42", DomainCategory.GENERAL),
    ]

    @classmethod
    def validate_and_compile_schema(cls, data: dict[str, Any]) -> RulesetState:
        """Parses and validates schema data in scratch space, running synthetic canaries
        against the candidate graph. Raises SchemaValidationError on any failure.
        """
        # 1. Validate Scaffolds
        scaffolds_raw = data.get("scaffolds", {})
        parsed_scaffolds: dict[DomainCategory, DomainScaffold] = {}
        for category in DomainCategory:
            if category.value not in scaffolds_raw:
                raise SchemaValidationError(f"Missing scaffold definition: '{category.value}'")
            entry = scaffolds_raw[category.value]
            for key in ("role", "output_contract", "verification_focus"):
                if not entry.get(key):
                    raise SchemaValidationError(f"Scaffold '{category.value}' missing field '{key}'")
            parsed_scaffolds[category] = DomainScaffold(
                role=entry["role"],
                output_contract=entry["output_contract"],
                verification_focus=entry["verification_focus"],
            )

        # 2. Validate Priority Gates
        raw_gates = data.get("priority_gates", [])
        if not isinstance(raw_gates, list) or len(raw_gates) == 0:
            raise SchemaValidationError("Schema must define at least one priority gate")

        parsed_gates: list[tuple[str, DomainCategory, re.Pattern[str]]] = []
        for g in raw_gates:
            gate_id = g.get("gate_id")
            domain_str = g.get("target_domain")
            pattern_str = g.get("pattern")
            if not gate_id or domain_str not in DomainCategory.__members__ or not pattern_str:
                raise SchemaValidationError(f"Malformed priority gate entry: {g}")
            try:
                compiled_pat = re.compile(pattern_str, re.IGNORECASE)
            except re.error as e:
                raise SchemaValidationError(f"Invalid regex in gate '{gate_id}': {e}") from e
            parsed_gates.append((gate_id, DomainCategory[domain_str], compiled_pat))

        # 3. Validate Scored Matrix
        raw_scored = data.get("scored_matrix", [])
        parsed_scored: list[tuple[DomainCategory, re.Pattern[str]]] = []
        for s in raw_scored:
            domain_str = s.get("target_domain")
            pattern_str = s.get("pattern")
            if domain_str not in DomainCategory.__members__ or not pattern_str:
                raise SchemaValidationError(f"Malformed scored matrix entry: {s}")
            try:
                compiled_pat = re.compile(pattern_str, re.IGNORECASE)
            except re.error as e:
                raise SchemaValidationError(f"Invalid regex in scored pattern: {e}") from e
            parsed_scored.append((DomainCategory[domain_str], compiled_pat))

        candidate_state = RulesetState(
            scaffolds=parsed_scaffolds,
            priority_gates=parsed_gates,
            scored_matrix=parsed_scored,
            version=data.get("version", "unknown"),
            loaded_at_ns=time.perf_counter_ns(),
        )

        # 4. Blue/Green Dry-Run Stage: Execute synthetic canary traffic
        for prompt, expected_domain in cls._CANARY_PAYLOADS:
            domain, gate_id = cls.detect_domain(prompt, candidate_state)
            if domain != expected_domain:
                raise SchemaValidationError(
                    f"Canary routing divergence for '{prompt[:30]}...': "
                    f"expected {expected_domain.value}, resolved {domain.value} via {gate_id}"
                )
            scaffold = candidate_state.scaffolds.get(domain)
            if not scaffold or not scaffold.role:
                raise SchemaValidationError(f"Canary failed: missing scaffold for resolved domain {domain.value}")

        return candidate_state

    @classmethod
    def get_audit_sink(cls) -> AuditSink:
        if cls._audit_sink is None:
            cls._audit_sink = AuditSink()
        return cls._audit_sink

    @classmethod
    def load_rules(cls, rules_path: Path | str | None = None) -> bool:
        """Blue/Green dry-run schema ingestion:
        1. Compiles and validates the new schema in scratch space.
        2. Executes synthetic dry-run verification against canary payloads.
        3. If validation succeeds, atomically rebinds cls._state.
        4. If validation fails, retains active ruleset without dropping traffic.
        """
        if rules_path:
            cls._rules_path = Path(rules_path)
        elif cls._rules_path is None:
            try:
                cls._rules_path = get_bundled_rules_path()
            except Exception:
                cls._rules_path = Path("rules.d/core_rules.json")

        target = cls._rules_path
        if not target.is_file():
            print(f"[!] Rule file does not exist: {target}")
            return False

        try:
            with open(target, "r", encoding="utf-8") as f:
                data: dict[str, Any] = json.load(f)
        except Exception as e:
            print(f"[!] Failed to parse JSON from {target}: {e}")
            return False

        try:
            # Scratch space compilation & synthetic dry-run validation
            candidate_state = cls.validate_and_compile_schema(data)

            # Atomic single-pointer swap (Blue/Green cutover)
            cls._state = candidate_state
            return True

        except Exception as e:
            print(f"[!] Rule validation failed (retaining active ruleset): {e}")
            return False

    @classmethod
    def _ensure_initialized(cls) -> RulesetState:
        if cls._state is None:
            if not cls.load_rules():
                raise SchemaValidationError("Fatal: Initial ruleset load failed on startup.")
        assert cls._state is not None
        return cls._state

    @staticmethod
    def sanitize_input(raw: str) -> tuple[str, int]:
        """Recursively eliminates operational envelope XML tags until fixed point is reached.
        Returns the sanitized text along with the recursion pass count.
        """
        cleaned = raw.strip()
        pat = re.compile(
            r"<\s*/?\s*(user_raw_request|system_directive|operational_standards|clarification_gate)\s*>",
            re.IGNORECASE,
        )
        passes = 0
        prev = None
        while prev != cleaned:
            prev = cleaned
            cleaned = pat.sub("", cleaned)
            passes += 1
        return cleaned.strip(), passes

    @classmethod
    def detect_domain(cls, text: str, state: RulesetState) -> tuple[DomainCategory, str]:
        lower = text.lower()

        # Check Ordered Priority Cascade
        for gate_id, domain, compiled_re in state.priority_gates:
            if compiled_re.search(lower):
                return domain, gate_id

        # Scored Matrix Density Fallback
        scores: dict[DomainCategory, int] = {cat: 0 for cat in DomainCategory}
        for domain, compiled_re in state.scored_matrix:
            scores[domain] += len(compiled_re.findall(lower))

        highest = max(scores, key=lambda k: scores[k])
        if scores[highest] > 0:
            return highest, "GATE_4_SCORED_MATRIX"

        return DomainCategory.GENERAL, "GATE_5_GENERAL_FALLBACK"

    @classmethod
    def compile(cls, raw_prompt: str, caller_identity: str | None = None) -> str:
        start_ns = time.perf_counter_ns()
        # Bind local reference to immutable state snapshot for thread isolation
        state = cls._ensure_initialized()

        sanitized_input, passes = cls.sanitize_input(raw_prompt)
        domain, firing_gate = cls.detect_domain(sanitized_input, state)
        scaffold = state.scaffolds[domain]

        compiled_prompt = f"""<system_directive>
You are an expert acting as a {scaffold.role}.
The user has provided a raw, everyday task. Your job is to deliver an exceptionally high-utility, professional result while eliminating ambiguity.
</system_directive>

<user_raw_request>
"{sanitized_input}"
</user_raw_request>

<operational_standards>
1. CLARIFICATION GATE:
   - If crucial information (e.g., specific dates, model numbers, jurisdiction, budget constraints, or relationship dynamics) is strictly required to give an accurate answer, pause and ask up to 3 brief, targeted questions first.
   - If the task can be answered with reasonable real-world assumptions, state your assumptions explicitly and proceed directly to the deliverable.

2. EXECUTION RULES:
   - Zero Fluff: Never start with "Sure, I can help with that", "Certainly", or generic compliments.
   - Direct Delivery: Begin immediately with the core deliverable or direct answer.
   - Deliverable Mandate: {scaffold.output_contract}
   - Quality Focus: {scaffold.verification_focus}

3. OUTPUT FORMAT:
   - Use clean Markdown with bold lead-ins for readability.
   - If providing a template, draft, or script, make it ready to copy-paste with obvious placeholders like [Your Name] or [Date].
</operational_standards>"""

        duration_ns = time.perf_counter_ns() - start_ns

        # Append execution record to immutable audit stream
        cls.get_audit_sink().record(
            raw_input=raw_prompt,
            sanitized_input=sanitized_input,
            target_domain=domain.value,
            firing_gate=firing_gate,
            sanitization_passes=passes,
            duration_ns=duration_ns,
            compiled_output=compiled_prompt,
            caller_identity=caller_identity,
        )

        return compiled_prompt.strip()

    @staticmethod
    def open_parts_ledger(db_path: Path | str = DEFAULT_PARTS_LEDGER_DB) -> sqlite3.Connection:
        """Opens parts_ledger.db with WAL mode, NORMAL sync, and 15.0s lock timeout parity."""
        target = Path(db_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(target, timeout=15.0)
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=15000;")
        except BaseException:
            conn.close()
            raise
        return conn

    @classmethod
    def flush_audit_sink(cls) -> None:
        """Flushes the asynchronous audit sink queue to persistent storage."""
        cls.get_audit_sink().flush()

    @classmethod
    def close_audit_sink(cls) -> None:
        """Closes the audit sink and flushes outstanding buffers."""
        cls.get_audit_sink().close()
