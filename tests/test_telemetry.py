"""Unit tests for iron_prompt_engine.telemetry."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iron_prompt_engine.telemetry import SysStalkerTelemetry


class TelemetryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sensor = SysStalkerTelemetry(target_drive="B:\\")

    def test_poll_vitals_returns_structured_dictionary(self) -> None:
        vitals = self.sensor.poll_vitals()
        self.assertIsInstance(vitals, dict)
        self.assertIn("timestamp", vitals)
        self.assertIn("cpu_percent", vitals)
        self.assertIn("ram_used_percent", vitals)
        self.assertIn("target_drive", vitals)
        self.assertIn("gpu", vitals)

    def test_cpu_and_ram_bounds(self) -> None:
        vitals = self.sensor.poll_vitals()
        cpu = vitals["cpu_percent"]
        ram = vitals["ram_used_percent"]
        self.assertGreaterEqual(cpu, 0.0)
        self.assertLessEqual(cpu, 100.0)
        self.assertGreaterEqual(ram, 0.0)
        self.assertLessEqual(ram, 100.0)

    def test_drive_stats_when_drive_exists(self) -> None:
        vitals = self.sensor.poll_vitals()
        if Path("B:\\").exists():
            drive_stats = vitals.get("drive_stats")
            self.assertIsNotNone(drive_stats)
            self.assertIn("total_gb", drive_stats)
            self.assertIn("free_gb", drive_stats)
            self.assertGreater(drive_stats["total_gb"], 0.0)


if __name__ == "__main__":
    unittest.main()
