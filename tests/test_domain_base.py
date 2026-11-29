"""Unit tests for iron_prompt_engine.domain_base."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Dict, List, Optional, Tuple
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iron_prompt_engine.domain_base import (
    BaseDomainContract,
    BaseDomainGate,
    BaseDomainProbe,
    DomainGateProtocol,
    DomainProbeProtocol,
)


class DummyGate(BaseDomainGate):
    @property
    def reject_phrases(self) -> Tuple[str, ...]:
        return ("dummy_filler", "unrealistic")

    @property
    def action_markers(self) -> Tuple[str, ...]:
        return ("test", "run", "verify")

    def validate(self, raw_input: str) -> Tuple[bool, str]:
        if "unrealistic" in raw_input:
            return False, "REJECTED"
        return True, "PASSED"


class DummyProbe(BaseDomainProbe):
    def poll_vitals(self, search_keywords: Optional[List[str]] = None) -> Dict[str, Any]:
        return {"status": "HEALTHY", "capacity": 100}

    def check_constraints(self, request_payload: Dict[str, Any]) -> List[str]:
        if request_payload.get("units", 0) > 100:
            return ["OVER_CAPACITY"]
        return []


class DomainBaseTests(unittest.TestCase):
    def test_gate_protocol_conformance(self) -> None:
        gate = DummyGate()
        self.assertIsInstance(gate, DomainGateProtocol)
        passed, msg = gate.validate("run safe operation")
        self.assertTrue(passed)
        failed, _ = gate.validate("run unrealistic operation")
        self.assertFalse(failed)

    def test_keyword_extraction_with_stopwords(self) -> None:
        gate = DummyGate()
        kws = gate.extract_keywords("Please order 5 boxes of sterile saline for the surgery")
        self.assertIn("sterile", kws)
        self.assertIn("saline", kws)
        self.assertIn("surgery", kws)
        self.assertNotIn("the", kws)
        self.assertNotIn("for", kws)
        self.assertNotIn("5", kws)

    def test_probe_protocol_conformance(self) -> None:
        probe = DummyProbe()
        self.assertIsInstance(probe, DomainProbeProtocol)
        vitals = probe.poll_vitals()
        self.assertEqual(vitals["capacity"], 100)
        warns = probe.check_constraints({"units": 150})
        self.assertEqual(warns, ["OVER_CAPACITY"])


if __name__ == "__main__":
    unittest.main()
