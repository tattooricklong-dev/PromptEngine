"""Unit tests for iron_prompt_engine.storeops package."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iron_prompt_engine.storeops import db, probe, compiler, exporter


class StoreOpsPackageTests(unittest.TestCase):
    def test_database_initialization_and_queries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            test_db = Path(tmp_dir) / "test_store.db"
            db.init_database(test_db)
            items = db.query_all_items(test_db)
            self.assertGreaterEqual(len(items), 5)

            filtered = db.query_items_by_keyword("milk", test_db)
            self.assertEqual(len(filtered), 1)
            self.assertEqual(filtered[0]["sku"], "SKU-MILK-01")

    def test_inventory_probe_calculations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            test_db = Path(tmp_dir) / "test_store.db"
            inv_probe = probe.InventoryProbe(db_path=test_db, max_order_budget_usd=250.0)
            vitals = inv_probe.poll_vitals(["energy"])
            self.assertEqual(vitals["max_order_budget_usd"], 250.0)
            self.assertEqual(len(vitals["inventory_records"]), 1)
            energy = vitals["inventory_records"][0]
            self.assertEqual(energy["sku"], "SKU-ENRG-02")
            self.assertEqual(energy["status"], "REORDER_REQUIRED")

    def test_clerk_gate_rejection_and_acceptance(self) -> None:
        gate = compiler.ClerkInputGate()
        valid, _ = gate.validate("order milk and wiper fluid")
        self.assertTrue(valid)

        invalid, reason = gate.validate("order everything synergy turnkey")
        self.assertFalse(invalid)
        self.assertIn("synergy", reason)

    def test_store_compiler_contract_generation(self) -> None:
        comp = compiler.StoreExecutionCompiler(max_order_budget_usd=300.0)
        job = comp.compile("order milk and energy drinks")
        self.assertEqual(job["status"], "COMPILED")
        self.assertIn("PrairieFarms_Direct", job["user_payload"])
        self.assertIn("CocaCola_Direct", job["user_payload"])
        self.assertIn("NEVER order more units than `available_shelf_space`", job["system_instruction"])

    def test_order_exporter_round_trip(self) -> None:
        markdown = """
        | SKU | Product Name | Vendor | Current Stock | Shelf Space | Reorder Units | Wholesale Cost | Line Total |
        | --- | --- | --- | --- | --- | --- | --- | --- |
        | SKU-MILK-01 | Whole Milk 1 Gallon | PrairieFarms_Direct | 4 | 20 | 16 | 3.10 | 49.60 |
        """
        items = exporter.OrderExporter.parse_markdown_table(markdown)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["sku"], "SKU-MILK-01")
        self.assertEqual(items[0]["line_total"], 49.60)

        with tempfile.TemporaryDirectory() as tmp_dir:
            csv_path = Path(tmp_dir) / "order.csv"
            sheet_path = Path(tmp_dir) / "sheet.txt"

            exporter.OrderExporter.export_csv(items, csv_path, store_id="STORE-TEST")
            self.assertTrue(csv_path.exists())
            self.assertIn("PrairieFarms_Direct", csv_path.read_text(encoding="utf-8"))

            exporter.OrderExporter.export_signed_sheet(items, sheet_path, store_id="STORE-TEST", budget_limit_usd=200.0)
            self.assertTrue(sheet_path.exists())
            self.assertIn("STORE MANAGER / OWNER APPROVAL", sheet_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
