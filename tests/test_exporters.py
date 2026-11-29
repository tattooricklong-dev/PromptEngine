"""Unit tests for iron_prompt_engine.exporters."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iron_prompt_engine.exporters import PurchaseOrderExporter, TableParser


class ExportersTests(unittest.TestCase):
    def test_markdown_table_parsing(self) -> None:
        table = """
        | SKU | Product Name | Vendor | Current Stock | Reorder Units | Total USD |
        | --- | --- | --- | --- | --- | --- |
        | SKU-01 | Surgical Drapes | Medline | 4 | 16 | 392.00 |
        | SKU-02 | Scalpel Blades | BD | 2 | 10 | 180.00 |
        """
        headers, rows = TableParser.parse_markdown(table)
        self.assertEqual(len(headers), 6)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["SKU"], "SKU-01")
        self.assertEqual(rows[1]["Product Name"], "Scalpel Blades")

    def test_csv_and_checksum_generation(self) -> None:
        headers = ["SKU", "Item", "Quantity"]
        rows = [{"SKU": "A1", "Item": "Item 1", "Quantity": "5"}]

        with tempfile.TemporaryDirectory() as tmp_dir:
            csv_path = Path(tmp_dir) / "output.csv"
            PurchaseOrderExporter.export_csv(headers, rows, csv_path, metadata={"doc_id": "TEST-101"})

            self.assertTrue(csv_path.exists())
            content = csv_path.read_text(encoding="utf-8")
            self.assertIn("# DOCUMENT_ID,TEST-101", content)
            self.assertIn("A1,Item 1,5", content)

    def test_markdown_audit_sheet_and_seal(self) -> None:
        headers = ["Tray ID", "Specialty", "Weight"]
        rows = [{"Tray ID": "TRAY-01", "Specialty": "Ortho", "Weight": "22.5 lbs"}]

        with tempfile.TemporaryDirectory() as tmp_dir:
            md_path = Path(tmp_dir) / "audit.md"
            PurchaseOrderExporter.export_markdown_audit_sheet(headers, rows, md_path)

            self.assertTrue(md_path.exists())
            text = md_path.read_text(encoding="utf-8")
            self.assertIn("SHA256:", text)
            self.assertIn("ZERO-HALLUCINATION VERIFIED", text)
            self.assertIn("TRAY-01", text)
            self.assertIn("Approving Supervisor", text)

    def test_html_print_sheet_generation(self) -> None:
        headers = ["ID", "Name"]
        rows = [{"ID": "1", "Name": "Sample"}]

        with tempfile.TemporaryDirectory() as tmp_dir:
            html_path = Path(tmp_dir) / "print.html"
            PurchaseOrderExporter.export_html_print_sheet(headers, rows, html_path)

            self.assertTrue(html_path.exists())
            content = html_path.read_text(encoding="utf-8")
            self.assertIn("<table", content)
            self.assertIn("<th>ID</th>", content)
            self.assertIn("<td>Sample</td>", content)
            self.assertIn("SHA256 SEAL:", content)


if __name__ == "__main__":
    unittest.main()
