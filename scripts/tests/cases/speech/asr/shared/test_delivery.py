"""Delivery negotiation and overrides without devices, native processes or network."""

import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.shared import speech_delivery
from scripts.launchers.speech.asr.shared import delivery, practice_models
from scripts.launchers.speech.asr.shared.streaming import live
from scripts.tests.shared.model_free import fixture_processes
from scripts.tests.shared.paths import CasePaths


class DeliveryTests(unittest.TestCase):
    def test_preference_chain_and_model_override_persistence(self):
        with CasePaths(__file__).temporary_directory() as folder:
            state = Path(folder) / "delivery.json"
            self.assertEqual(
                speech_delivery.resolve("tts", "one", ["streaming", "chunked", "whole"], path=state)["mode"],
                "streaming",
            )
            speech_delivery.save("tts", "one", "whole", path=state)
            self.assertEqual(speech_delivery.resolve("tts", "one", ["streaming", "whole"], path=state)["mode"], "whole")
            self.assertEqual(
                speech_delivery.resolve("tts", "two", ["streaming", "whole"], path=state)["mode"], "streaming"
            )
            speech_delivery.save("tts", "one", "auto", path=state)
            self.assertEqual(speech_delivery.overrides(path=state), {})
            speech_delivery.save("llm", "chat", "chunked", path=state)
            self.assertEqual(
                speech_delivery.resolve("llm", "chat", ["streaming", "whole"], path=state)["mode"], "whole"
            )
            with self.assertRaises(ValueError):
                speech_delivery.save("tts", "one", "unsupported-mode", path=state)

    def test_asr_does_not_confuse_vad_segments_with_streaming(self):
        self.assertEqual(delivery._asr_plan(profile_cfg.AsrStartupEngine.AUDIOCPP, {})["mode"], "streaming")
        self.assertEqual(delivery._asr_plan(profile_cfg.AsrStartupEngine.QWEN3_AUDIOCPP, {})["mode"], "streaming")
        self.assertEqual(delivery._asr_plan(profile_cfg.AsrStartupEngine.WHISPER_VULKAN, {})["mode"], "chunked")
        self.assertEqual(delivery._asr_plan(profile_cfg.AsrStartupEngine.PARAKEET_FLUID, {})["mode"], "chunked")
        self.assertEqual(delivery._asr_plan(profile_cfg.AsrStartupEngine.QWEN3_ASR, {})["mode"], "whole")
        self.assertFalse(live.supported(profile_cfg.AsrStartupEngine.AUDIOCPP, {"asr:audiocpp-nemotron": "whole"}))

    def test_tts_capability_and_request_format_are_preserved(self):
        """Supertonic's packaged spec declares no locale field, so a client `language` is dropped and.

        the model's own voice option stands. The
        language comes from the text.
        """
        spec = {
            "id": profile_cfg.LANGUAGE_PRACTICE.tts_model,
            "family": "supertonic",
            "path": "unused",
            "mode": "streaming",
        }
        self.assertEqual(delivery.tts_plan(spec=spec, values={})["mode"], "streaming")
        payload = practice_models.speech_body(
            {"input": "Bonjour", "voice": "ff_siwis", "options": {"language": "fr-fr"}},
            spec=spec,
            values={},
            model_id=spec["id"],
        )
        self.assertTrue(payload["stream"])
        self.assertEqual(payload["response_format"], "pcm")
        options = payload["options"]
        assert isinstance(options, dict)
        self.assertNotIn("language", options)
        self.assertEqual(options["voice_id"], speech_cfg.SUPERTONIC_TTS.voice)
        buffered = {**spec, "mode": "buffered"}
        self.assertEqual(delivery.tts_plan(spec=buffered, values={})["mode"], "chunked")
        with self.assertRaisesRegex(ValueError, "Streaming is not supported"):
            practice_models.speech_body(
                {"input": "Bonjour", "stream": True}, spec=buffered, values={}, model_id=spec["id"]
            )

    def test_override_route_rejects_arbitrary_model_ids(self):
        handler = SimpleNamespace()
        controls = SimpleNamespace(catalog=lambda: {"tts": [{"id": "registered"}]})
        errors: list[tuple[object, ...]] = []
        saved: list[tuple[object, ...]] = []
        self.assertTrue(
            delivery.route(
                handler,
                "POST",
                "/workspace/delivery",
                controls,
                body_reader=lambda _handler: b'{"stage":"tts","model":"arbitrary","mode":"whole"}',
                error_sender=lambda *args: errors.append(args),
                save=lambda *args: saved.append(args),
            )
        )
        self.assertEqual(errors[0][1], 400)
        self.assertEqual(saved, [])

    @fixture_processes()
    def test_browser_delivery_negotiation(self):
        result = subprocess.run(
            [coding_clients.PI_CLIENT.runtime_cmd, str(Path(__file__).with_name("delivery.cjs"))],
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
