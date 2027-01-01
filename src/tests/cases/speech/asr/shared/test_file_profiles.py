"""Model-free contracts for the additional ASR file adapters."""

import unittest
from pathlib import Path

from src.benchmarks.speech.asr.metrics import pooled_scores, unicode_errors
from src.config import project_config as project_cfg
from src.config.models import api as model_cfg
from src.config.speech.asr.file_profiles import ASR_FILE_PROFILES
from src.launchers.speech.asr.shared.file_cli import _build_command, _required_files
from src.shared.platform.executables import same_executable_name


class FileProfiles(unittest.TestCase):
    def test_latency_separates_clip_end_from_estimated_speech_end(self):
        from src.tests.cases.probes.asr.latency import latency_metrics

        result = latency_metrics({"audio_start": 0.1, "first_text": 1.1, "audio_end": 5.4, "final_text": 5.6}, 5.3, 4.8)
        self.assertAlmostEqual(result["first_text_seconds"], 1)
        self.assertAlmostEqual(result["final_after_audio_end_seconds"], 0.2)
        self.assertAlmostEqual(result["final_after_estimated_speech_end_seconds"], 0.7)
        self.assertAlmostEqual(result["pacing_elapsed_seconds"], 5.3)

    def test_new_asr_profiles_keep_modes_models_and_generated_configs_distinct(self):
        from src.launchers.speech.asr.shared.resident_profiles import audio_config, clean_transcript, profiles

        self.assertEqual(audio_config("audiocpp-vulkan")["models"][0]["family"], "nemotron_asr")
        from src.launchers.speech.both.audiocpp import asr as audiocpp_asr

        practice = audiocpp_asr.speech_config(9999, "audiocpp-nemotron")
        self.assertEqual(practice["models"][0]["family"], "nemotron_asr", "practice engine ids map to their profile")
        self.assertEqual(audiocpp_asr.profile_for("audiocpp-qwen3"), "audiocpp-qwen3")
        self.assertEqual(clean_transcript("audiocpp-vulkan", "en\tHello there"), "en\tHello there")
        audio = Path("sample.wav")
        qwen = audio_config("audiocpp-qwen3")
        self.assertEqual(qwen["models"][0]["family"], "qwen3_asr")
        self.assertTrue(qwen["models"][0]["session_options"]["packed_projections"])
        self.assertEqual(qwen["models"][0]["session_options"]["kv_cache_type"], "f16")
        self.assertEqual(qwen["models"][0]["mode"], "offline")
        self.assertNotIn("default_request_options", qwen["models"][0])
        streaming = audio_config("audiocpp-qwen3", mode="streaming")["models"][0]
        self.assertEqual(streaming["mode"], "streaming")
        self.assertEqual(streaming["default_request_options"]["audio_chunk_duration_sec"], 3)
        self.assertIn("--session-option", _build_command("audiocpp-qwen3", audio))
        command = _build_command("parakeetcpp-nemotron-streaming", audio, "streaming")
        self.assertIn("--stream", command)
        self.assertNotIn("--vad", command)
        self.assertIn("cpu", Path(command[0]).parts)
        from src.launchers.speech.asr.shared.file_cli import environment

        profile = ASR_FILE_PROFILES["parakeetcpp-nemotron-streaming"]
        self.assertEqual(environment(profile, "streaming")["PARAKEET_DEVICE"], "cpu")
        self.assertEqual(environment(profile, "offline")["PARAKEET_DEVICE"], "gpu")
        self.assertIn("--vad", _build_command("parakeetcpp-v3", audio))
        with self.assertRaises(ValueError):
            _build_command("parakeetcpp-v3", audio, "streaming")
        self.assertIn("--vad", _build_command("parakeetcpp-fluid", audio))
        with self.assertRaises(ValueError):
            _build_command("parakeetcpp-fluid", audio, "streaming")
        self.assertFalse(ASR_FILE_PROFILES["parakeetcpp-v3"].server_accepts_language)
        self.assertFalse(ASR_FILE_PROFILES["parakeetcpp-fluid"].server_accepts_language)
        executable = profiles(
            12345,
            qwen_command=lambda: ["qwen", "--port", "12345"],
            cohere_command=lambda: ["cohere", "--port", "12345"],
        )["parakeetcpp-v3"][0][0]
        self.assertTrue(same_executable_name(executable, project_cfg.exe_name("parakeet-server")))

    def test_summary_pools_error_counts_instead_of_averaging_clip_rates(self):
        base = {
            "status": "completed",
            "engine": "demo",
            "mode": "offline",
            "seconds_including_startup": 1,
            "rtf_including_startup": 0.1,
            "reference_characters": 10,
            "cer": 0,
        }
        rows = [{**base, "reference_words": 10, "wer": 0.1}, {**base, "reference_words": 90, "wer": 0}]
        result = pooled_scores(rows)
        self.assertEqual(result["pooled_wer"], 0.01)
        self.assertEqual(result["samples"], 2)

    def test_commands_use_explicit_local_weights_and_same_audio(self):
        audio = project_cfg.DATA_DIR / "input/example.wav"
        for engine, profile in ASR_FILE_PROFILES.items():
            with self.subTest(engine=engine):
                command = _build_command(engine, audio)
                self.assertEqual(command[0], str(profile.executable))
                self.assertIn(str(audio), command)
                self.assertTrue(all(path.is_absolute() for path in _required_files(profile)))
                self.assertIn(str(model_cfg.path(profile.models[0])), " ".join(command))

    def test_modes_never_silently_fall_back(self):
        for engine in ("speechcpp",):
            with self.subTest(engine=engine), self.assertRaisesRegex(ValueError, "configured modes"):
                _build_command(engine, Path("sample.wav"), "streaming")
        self.assertIn("--stream", _build_command("nemo-speechcpp", Path("sample.wav"), "streaming"))
        self.assertIn("streaming", _build_command("audiocpp-vulkan", Path("sample.wav"), "streaming"))

    def test_live_modes_use_local_vad_and_do_not_include_fake_file(self):
        command = _build_command("speechcpp", None, "live")
        self.assertIn("--live", command)
        self.assertIn(str(model_cfg.path("asr/silero-vad/silero-vad-309K-v6.2-F32.gguf")), command)
        self.assertNotIn("None", command)
        with self.assertRaisesRegex(ValueError, "input"):
            _build_command("speechcpp", None)
        with self.assertRaisesRegex(ValueError, "cannot be combined"):
            _build_command("speechcpp", Path("recording.wav"), "live")

    def test_unicode_scores_keep_non_latin_text_and_accents(self):
        self.assertEqual(unicode_errors("\u4f60\u597d", "\u4f60\u597d")["cer"], 0)
        self.assertEqual(unicode_errors("\u4f60\u597d", "\u4f60\u4eec")["cer"], 0.5)
        self.assertGreater(unicode_errors("caf\u00e9", "cafe")["cer"], 0)


if __name__ == "__main__":
    unittest.main()
