"""Workbench VRAM probe helpers keep stage order, image prompts and null measurements."""

import unittest
from types import SimpleNamespace

from scripts.tests.cases.probes import workbench_vram as probe


class WorkbenchVramProbeTests(unittest.TestCase):
    def test_active_stages_keep_shared_order_and_skip_unloaded(self):
        lifecycle = {
            "stages": {
                "asr": {"mode": "unloaded"},
                "tts": {"mode": "preload"},
                "llm": {"mode": "load_on_first"},
                "image": {"mode": "evictable"},
                "videogen": {"mode": "unloaded"},
            }
        }
        self.assertEqual(probe.active_stages(lifecycle), ["tts", "llm", "image"])

    def test_active_stages_handles_a_missing_payload(self):
        self.assertEqual(probe.active_stages({"loaded": False}), [])

    def test_image_request_combines_speaker_description_and_reply(self):
        loras = [{"file": "style.safetensors", "weight": 0.6}]
        payload = probe.image_request_payload("a red cube", "short hair", loras)
        self.assertEqual(payload["prompt"], "short hair, a red cube")
        self.assertEqual(payload["loras"], loras)
        self.assertEqual(payload["response_format"], "b64_json")

    def test_image_request_omits_empty_description_and_loras(self):
        payload = probe.image_request_payload("a red cube", "", [])
        self.assertEqual(payload, {"prompt": "a red cube", "response_format": "b64_json"})

    def test_memory_snapshot_keeps_missing_fields_null(self):
        snapshot = SimpleNamespace(
            used_mb=100.0,
            process_used_mb=None,
            other_ai_mb=None,
            other_non_ai_mb=50.0,
            total_mb=16000.0,
            available_mb=None,
        )
        row = probe.memory_snapshot(snapshot)
        self.assertIsNotNone(row)
        assert row is not None
        self.assertIsNone(row["process_used_mb"])
        self.assertIsNone(probe.memory_snapshot(None))


if __name__ == "__main__":
    unittest.main()
