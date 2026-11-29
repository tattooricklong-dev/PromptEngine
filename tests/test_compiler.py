"""Unit tests for iron_prompt_engine.compiler."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iron_prompt_engine.compiler import (
    ExecutionCompiler,
    InputValidator,
    PipelineValidationError,
    ReviewFocus,
    SpecificationProfile,
)


class CompilerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.compiler = ExecutionCompiler()

    def test_validates_and_compiles_clean_prompt(self) -> None:
        res = self.compiler.compile(
            "audit disk write queue when load spikes",
            profile=SpecificationProfile.TECHNICAL_SPEC,
            focus=ReviewFocus.FAILURE_MODE_AUDIT,
        )
        self.assertEqual(res["status"], "COMPILED")
        self.assertEqual(res["profile"], "technical_spec")
        self.assertIn("Do not simulate capabilities or invent telemetry hooks", res["system_instruction"])
        self.assertEqual(res["user_payload"], "audit disk write queue when load spikes")

    def test_rejects_empty_payload(self) -> None:
        with self.assertRaises(PipelineValidationError) as ctx:
            self.compiler.compile("   \n\t  ")
        self.assertIn("empty", str(ctx.exception))

    def test_rejects_buzzword_filler(self) -> None:
        with self.assertRaises(PipelineValidationError) as ctx:
            self.compiler.compile("execute turnkey synergy across all systems")
        self.assertIn("Low-density filler detected", str(ctx.exception))

    def test_rejects_missing_action_verb(self) -> None:
        with self.assertRaises(PipelineValidationError) as ctx:
            self.compiler.compile("the brown fox jumps over the lazy dog")
        self.assertIn("Missing operational action verb", str(ctx.exception))

    def test_allows_inquiry_markers(self) -> None:
        res = self.compiler.compile("why is RTX VRAM utilization high?")
        self.assertEqual(res["status"], "COMPILED")

    def test_profile_from_string_robustness(self) -> None:
        prof = SpecificationProfile.from_str("procedural_audit")
        self.assertEqual(prof, SpecificationProfile.PROCEDURAL_AUDIT)

        # Fallback to default
        fallback = SpecificationProfile.from_str("nonexistent_profile")
        self.assertEqual(fallback, SpecificationProfile.TECHNICAL_SPEC)

    def test_telemetry_vitals_override(self) -> None:
        mock_vitals = {
            "cpu_percent": 12.0,
            "ram_used_percent": 45.0,
            "gpu": {"name": "RTX 4080", "vram_used_mb": 4096.0},
        }
        res = self.compiler.compile(
            "audit hardware saturation",
            with_vitals=True,
            vitals_override=mock_vitals,
        )
        self.assertIn("vitals", res)
        self.assertIn("LIVE HARDWARE VITALS INJECTOR", res["user_payload"])
        self.assertIn("RTX 4080", res["user_payload"])
        self.assertIn("Grounded live hardware telemetry is attached", res["system_instruction"])


if __name__ == "__main__":
    unittest.main()
