"""Unit tests for iron_prompt_engine.sterile_supply_probe."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iron_prompt_engine.sterile_supply_probe import (
    AAMI_MAX_TRAY_WEIGHT_LBS,
    SterileSupplyCompiler,
    SterileSupplyGate,
    SterileSupplyProbe,
    init_clinical_database,
)


class SterileSupplyTests(unittest.TestCase):
    def test_database_initialization_and_tray_weights(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = Path(tmp_dir) / "test_clinical.db"
            init_clinical_database(db_path)
            probe = SterileSupplyProbe(db_path=db_path)
            vitals = probe.poll_vitals()

            self.assertEqual(vitals["aami_tray_weight_limit_lbs"], 25.0)
            self.assertGreaterEqual(len(vitals["trays"]), 4)

            # Check AAMI ST79 violation detection
            violations = vitals["aami_overweight_violations"]
            self.assertEqual(len(violations), 1)
            self.assertEqual(violations[0]["tray_id"], "TRAY-SPINE-02")
            self.assertGreater(violations[0]["weight_lbs"], AAMI_MAX_TRAY_WEIGHT_LBS)

            # Check expired sterility detection
            self.assertIn("TRAY-LAP-03", vitals["expired_sterility_trays"])

    def test_gate_validation(self) -> None:
        gate = SterileSupplyGate()
        passed, _ = gate.validate("schedule trays for morning knee replacement")
        self.assertTrue(passed)

        failed, msg = gate.validate("order as much as possible for tomorrow")
        self.assertFalse(failed)
        self.assertIn("as much as possible", msg)

        empty, msg = gate.validate("   ")
        self.assertFalse(empty)
        self.assertIn("empty", msg)

    def test_aami_overweight_clamp_in_compiler(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = Path(tmp_dir) / "test_clinical.db"
            init_clinical_database(db_path)
            compiler = SterileSupplyCompiler(probe=SterileSupplyProbe(db_path=db_path))

            job = compiler.compile("schedule and prepare TRAY-SPINE-02 for spinal surgery")
            self.assertEqual(job["status"], "COMPILED")
            self.assertGreater(len(job["clamp_warnings"]), 0)
            warning_text = "\n".join(job["clamp_warnings"])
            self.assertIn("AAMI ST79 MANDATORY REJECTION", warning_text)
            self.assertIn("26.4 lbs", warning_text)

    def test_emergency_reserve_clamp_on_excess_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = Path(tmp_dir) / "test_clinical.db"
            init_clinical_database(db_path)
            compiler = SterileSupplyCompiler(probe=SterileSupplyProbe(db_path=db_path))

            # Case demand for TRAY-ORTHO-01 is 3 cases + 10% reserve (1) = 4 max authorized.
            # Requesting 10 trays must trigger clamp.
            job = compiler.compile("order 10 trays of Major Joint Arthroplasty Set TRAY-ORTHO-01 for surgery")
            warning_text = "\n".join(job["clamp_warnings"])
            self.assertIn("CLINICAL LOGISTICS CLAMP", warning_text)
            self.assertIn("MAX AUTHORIZED: 4", warning_text)
            self.assertIn("Rejected excess of 6 units", warning_text)


if __name__ == "__main__":
    unittest.main()
