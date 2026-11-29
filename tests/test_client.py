"""Unit tests for iron_prompt_engine.client."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iron_prompt_engine.client import ModelInferenceClient


class ClientTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = ModelInferenceClient(
            api_endpoint="http://127.0.0.1:11434/api/generate",
            model="llama3",
        )

    def test_packet_preparation_without_execution(self) -> None:
        payload = {
            "system_instruction": "Strict systems spec.",
            "user_prompt": "Audit VRAM usage.",
        }
        packet = self.client.dispatch(payload, temperature=0.15, execute=False)
        self.assertEqual(packet["state"], "DISPATCH_READY")
        self.assertEqual(packet["model"], "llama3")
        self.assertEqual(packet["target_endpoint"], "http://127.0.0.1:11434/api/generate")
        self.assertEqual(packet["request_body"]["options"]["temperature"], 0.15)
        self.assertEqual(packet["request_body"]["system"], "Strict systems spec.")

    def test_unreachable_endpoint_handling(self) -> None:
        # Test client resilience when target port is unreachable
        dead_client = ModelInferenceClient(api_endpoint="http://127.0.0.1:59999/api/generate")
        self.assertFalse(dead_client.is_endpoint_healthy(timeout=0.5))

        res = dead_client.dispatch(
            {"system_instruction": "Test", "user_prompt": "Test"},
            execute=True,
            timeout=0.5,
        )
        self.assertIn(res["state"], ("ENDPOINT_UNAVAILABLE", "EXECUTION_FAILED"))
        self.assertIn("error", res)


if __name__ == "__main__":
    unittest.main()
