#!/usr/bin/env python3
"""
MODULE: iron_prompt_engine.domain_base
PURPOSE: Abstract base protocols and classes for domain-specific operational middleware adapters.
COMPLIANCE: Python standard library abc and typing only (Zero External Dependencies).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Protocol, Tuple, runtime_checkable


@runtime_checkable
class DomainGateProtocol(Protocol):
    """Protocol defining input validation gate requirements."""

    def validate(self, raw_input: str) -> Tuple[bool, str]:
        """Verify incoming prompt passes syntax, action intent, and domain constraints."""
        ...


@runtime_checkable
class DomainProbeProtocol(Protocol):
    """Protocol defining real-world state and constraint probing."""

    def poll_vitals(self, search_keywords: Optional[List[str]] = None) -> Dict[str, Any]:
        """Sample cold ground-truth state from database, sensors, or filesystem."""
        ...


class BaseDomainGate(ABC):
    """
    Abstract Base Gate for pre-flight domain input sanitization.
    Subclasses define domain buzzwords, rejected phrases, and mandatory action verbs.
    """

    @property
    @abstractmethod
    def reject_phrases(self) -> Tuple[str, ...]:
        """Tuple of rejected low-density filler and forbidden phrases."""
        ...

    @property
    @abstractmethod
    def action_markers(self) -> Tuple[str, ...]:
        """Tuple of mandatory operational action markers."""
        ...

    @abstractmethod
    def validate(self, raw_input: str) -> Tuple[bool, str]:
        """Validate input payload. Returns (passed: bool, message: str)."""
        ...

    def extract_keywords(self, raw_input: str, stopwords: Optional[set[str]] = None) -> List[str]:
        """Utility keyword extractor for domain inventory or item matching."""
        import re

        default_stops = {
            "the", "a", "an", "and", "or", "for", "with", "to", "of", "in",
            "at", "by", "from", "please", "we", "need", "get", "order"
        }
        active_stops = stopwords or default_stops
        words = re.findall(r"\b[A-Za-z0-9\-_]+\b", raw_input.lower())
        return [w for w in words if w not in active_stops and len(w) > 2 and not w.isdigit()]


class BaseDomainProbe(ABC):
    """
    Abstract Base Probe for ground-truth telemetry, inventory, or physical state.
    Subclasses bind directly to POS databases, sensor loops, or logistics stores.
    """

    @abstractmethod
    def poll_vitals(self, search_keywords: Optional[List[str]] = None) -> Dict[str, Any]:
        """Poll the operational substrate for current capacity, inventory, and constraints."""
        ...

    @abstractmethod
    def check_constraints(self, request_payload: Dict[str, Any]) -> List[str]:
        """Evaluate request against physical bounds (weight, capacity, budget, sterile expiration)."""
        ...


class BaseDomainContract(ABC):
    """
    Abstract Base Contract Synthesizer.
    Builds unambiguous, zero-hallucination system instructions grounded in probed reality.
    """

    @abstractmethod
    def build_system_contract(
        self,
        profile: str,
        vitals_snapshot: Dict[str, Any],
        clamp_warnings: List[str],
    ) -> str:
        """Synthesize strict LLM system instruction enforcing reality bounds."""
        ...
