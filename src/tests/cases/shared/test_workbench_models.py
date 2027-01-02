"""Models page contracts: static and measured VRAM plus merged packages."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any

from src.launchers.workbench import ui_metadata
from src.launchers.workbench.views import models_view
from src.shared.platform.selection import WINDOWS_PLATFORM


class WorkbenchModelTests(unittest.TestCase):
    def test_models_report_estimated_and_measured_vram(self):
        from src.launchers.shared.services import vram_estimate

        with TemporaryDirectory() as folder:
            weights = Path(folder) / "weights.gguf"
            weights.write_bytes(
                b"GGUF" + (2).to_bytes(4, "little") + (0).to_bytes(8, "little") + (0).to_bytes(8, "little")
            )
            model = SimpleNamespace(
                label="z/measured", group="z", category="llm-chat", path=weights, filename="weights.gguf", notes=""
            )
            rows = models_view.model_rows(
                models=[model],
                packages=(),
                measured_reader=lambda: {"z/measured": 1234.5},
                measurement_reader=lambda: [{"model_id": "z/measured", "framework": "llamacpp", "stage": "llm"}],
            )
            self.assertEqual(rows[0]["estimated_vram_mb"], 400.0)
            self.assertEqual(rows[0]["real_vram_mb"], 1234.5)
            self.assertEqual(rows[0]["measurements"][0]["framework"], "llamacpp")
            measurements = Path(folder) / "measurements.json"
            vram_estimate.record_vram_measurement("z/one", "llamacpp", "llm", process_peak_mb=123.46, path=measurements)
            vram_estimate.record_vram_measurement("z/two", "llamacpp", "llm", process_peak_mb=67.89, path=measurements)
            self.assertEqual(vram_estimate.read_measured_vram(path=measurements), {"z/one": 123.5, "z/two": 67.9})

    def test_measurements_match_catalog_by_basename_and_expose_basename_rows(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            models = [
                SimpleNamespace(
                    label="asr/cohere-transcribe-2.0-q8_0/cohere-transcribe-2.0-q8_0.gguf",
                    group="speech/asr/audiocpp",
                    category="asr",
                    path=base / "missing-audio.gguf",
                    filename="cohere.gguf",
                    notes="",
                ),
                SimpleNamespace(
                    label="asr/cohere-transcribe-2.0-q8_0/cohere-transcribe-2.0-q8_0-main.gguf",
                    group="speech/asr/llamacpp",
                    category="asr",
                    path=base / "missing-llama.gguf",
                    filename="cohere.gguf",
                    notes="",
                ),
                SimpleNamespace(
                    label="image/nova3d-xl",
                    group="imagegen",
                    category="image",
                    path=base / "missing-image.bin",
                    filename="nova.bin",
                    notes="",
                ),
            ]
            measurements = [
                {
                    "model_id": "asr/audiocpp/cohere-transcribe-2.0-q8_0",
                    "framework": "audiocpp",
                    "stage": "asr",
                    "process_peak_mb": 2304.6,
                    "updated": "2026-12-18T00:00:00+00:00",
                },
                {
                    "model_id": "sdcpp/nova3d-xl",
                    "framework": "sdcpp",
                    "stage": "image",
                    "process_peak_mb": 3254.5,
                    "updated": "2026-12-18T00:00:00+00:00",
                },
                {
                    "model_id": "old/orphan-model",
                    "framework": "audiocpp",
                    "stage": "asr",
                    "process_peak_mb": 10.0,
                    "updated": "2026-12-18T00:00:00+00:00",
                },
            ]
            rows = models_view.model_rows(
                models=models, packages=(), measured_reader=lambda: {}, measurement_reader=lambda: measurements
            )
            by_id = {row["id"]: row for row in rows}
            self.assertEqual(
                by_id["asr/cohere-transcribe-2.0-q8_0/cohere-transcribe-2.0-q8_0.gguf"]["real_vram_mb"], 2304.6
            )
            self.assertEqual(
                len(by_id["asr/cohere-transcribe-2.0-q8_0/cohere-transcribe-2.0-q8_0.gguf"]["measurements"]), 1
            )
            self.assertIsNone(
                by_id["asr/cohere-transcribe-2.0-q8_0/cohere-transcribe-2.0-q8_0-main.gguf"]["real_vram_mb"]
            )
            self.assertEqual(by_id["image/nova3d-xl"]["real_vram_mb"], 3254.5)
            exposed = models_view.measurement_rows(measurements)
            self.assertEqual(
                {row["model"] for row in exposed}, {"cohere-transcribe-2.0-q8_0", "nova3d-xl", "orphan-model"}
            )
            self.assertTrue(all("/" not in row["model"] for row in exposed))

    def test_measurement_rows_flag_default_frameworks_per_stage(self):
        from src.config.shared.framework_defaults import DEFAULT_FRAMEWORKS

        video_default = DEFAULT_FRAMEWORKS["videogen"]
        measurements = [
            {"model_id": "a/asr", "framework": DEFAULT_FRAMEWORKS["asr"], "stage": "asr"},
            {"model_id": "b/image", "framework": DEFAULT_FRAMEWORKS["image"], "stage": "image"},
            {"model_id": "c/video", "framework": video_default or "other-framework", "stage": "videogen"},
            {"model_id": "d/image", "framework": "other-framework", "stage": "image"},
            {"model_id": "e/unknown", "framework": "other-framework", "stage": "unknown-stage"},
        ]
        rows = models_view.measurement_rows(measurements)
        self.assertEqual([row["default"] for row in rows][:2], [True, True])
        self.assertEqual([row["default"] for row in rows][3:], [False, False])
        self.assertEqual(rows[2]["default"], video_default is not None)
        self.assertEqual([row["default_model"] for row in rows], [False, False, False, False, False])

    def test_model_rows_and_measurements_report_assumed_llm_contexts(self):
        from src.config.models import api as model_cfg
        from src.config.shared import contexts

        coding = next(model for model in model_cfg.MODELS if model.category == "llm-coding")
        chat = next(model for model in model_cfg.MODELS if model.category == "llm-chat")
        image = next(model for model in model_cfg.MODELS if model.category == "image")

        def model(label, category):
            return SimpleNamespace(
                label=label, group="z", category=category, path=Path("missing") / label, filename="x", notes=""
            )

        models = [model("z/coding", coding.category), model("z/chat", chat.category), model("z/image", image.category)]
        rows = models_view.model_rows(
            models=models, packages=(), measured_reader=lambda: {}, measurement_reader=lambda: []
        )
        self.assertEqual(
            {row["id"]: row["context_tokens"] for row in rows},
            {"z/coding": contexts.REPO_WORK, "z/chat": contexts.CHAT, "z/image": None},
        )
        measurements = [
            {"model_id": f"z/{coding.label.rsplit('/', 1)[-1]}", "framework": "llamacpp", "stage": "llm"},
            {"model_id": f"z/{chat.label.rsplit('/', 1)[-1]}", "framework": "llamacpp", "stage": "llm"},
            {"model_id": f"z/{image.label.rsplit('/', 1)[-1]}", "framework": "sdcpp", "stage": "image"},
        ]
        measured = {row["model"]: row["context_tokens"] for row in models_view.measurement_rows(measurements)}
        self.assertEqual(measured[models_view._measurement_model_name(coding.label)], contexts.REPO_WORK)
        self.assertEqual(measured[models_view._measurement_model_name(chat.label)], contexts.CHAT)
        self.assertIsNone(measured[models_view._measurement_model_name(image.label)])
        self.assertEqual(contexts.model_context("llm-coding-dense"), contexts.REPO_WORK)

    def test_measurement_rows_collapse_builds_to_latest_per_combination(self):
        measurements = [
            {
                "model_id": "tts/breeze-tts-2-q4_0.gguf",
                "framework": "audiocpp",
                "stage": "tts",
                "build": "vulkan",
                "process_peak_mb": 3000.0,
                "updated": "2026-01-01T00:00:00+00:00",
            },
            {
                "model_id": "audiocpp/breeze-tts-2-q4_0",
                "framework": "audiocpp",
                "stage": "tts",
                "build": "vulkan",
                "process_peak_mb": 3509.2,
                "updated": "2026-02-01T00:00:00+00:00",
            },
            {
                "model_id": "asr/audiocpp/cohere-transcribe-2.0-q8_0",
                "framework": "audiocpp",
                "stage": "asr",
                "process_peak_mb": 2304.6,
                "updated": "2026-02-01T00:00:00+00:00",
            },
        ]
        rows = models_view.measurement_rows(measurements)
        self.assertEqual(len(rows), 2)
        breeze = [row for row in rows if row["model"] == "breeze-tts-2-q4_0"]
        self.assertEqual(len(breeze), 1)
        self.assertEqual(breeze[0]["process_peak_mb"], 3509.2)

    def test_measurement_rows_prefer_default_build_over_newer_other_build(self):
        measurements = [
            {
                "model_id": "tts/breeze-tts-2-q4_0.gguf",
                "framework": "audiocpp",
                "stage": "tts",
                "build": "vulkan",
                "process_peak_mb": 3000.0,
                "updated": "2026-01-01T00:00:00+00:00",
            },
            {
                "model_id": "tts/breeze-tts-2-q4_0.gguf",
                "framework": "audiocpp",
                "stage": "tts",
                "build": "rocm",
                "process_peak_mb": 3500.0,
                "updated": "2026-02-01T00:00:00+00:00",
            },
        ]
        rows = models_view.measurement_rows(measurements)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["build"], "vulkan")
        self.assertEqual(rows[0]["process_peak_mb"], 3000.0)

    def test_measurement_rows_match_default_llm_model_case_insensitively(self):
        from src.config import launcher_profiles as profile_cfg

        model_id = profile_cfg.DEFAULT_LLM.upper()
        rows = models_view.measurement_rows([{"model_id": model_id, "framework": "llamacpp", "stage": "llm"}])
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["default"])
        self.assertTrue(rows[0]["default_model"])
        self.assertEqual(rows[0]["section"], "default_framework_default_model")

    def test_real_vram_usage_sections_cover_defaults_matrix(self):
        from src.config.shared.framework_defaults import DEFAULT_FRAMEWORKS

        cases = [
            (
                DEFAULT_FRAMEWORKS["asr"],
                "asr",
                "cohere-transcribe-2.0-q8_0",
                True,
                True,
                "default_framework_default_model",
            ),
            (DEFAULT_FRAMEWORKS["tts"], "tts", "other-tts", True, False, "default_framework_other_model"),
            ("other-framework", "image", "nova3d-xl", False, True, "other_framework_default_model"),
            ("other-framework", "image", "other-model", False, False, "no_defaults"),
        ]
        measurements = [
            {"model_id": f"{framework}/{model}", "framework": framework, "stage": stage}
            for framework, stage, model, _default, _default_model, _section in cases
        ]
        rows = models_view.measurement_rows(measurements)
        self.assertEqual(
            [(row["default"], row["default_model"], row["section"]) for row in rows],
            [
                (default, default_model, section)
                for _framework, _stage, _model, default, default_model, section in cases
            ],
        )
        self.assertIn("cohere-transcribe-2.0-q8_0", models_view._default_model_names_for_stage("asr"))
        self.assertIn("nova3d-xl", models_view._default_model_names_for_stage("image"))

    def test_ui_metadata_lists_the_four_real_vram_sections(self):
        sections = ui_metadata.ui_metadata()["measurement_sections"]
        self.assertEqual(len(sections), 4)
        self.assertEqual(
            [section["id"] for section in sections],
            [
                "default_framework_default_model",
                "default_framework_other_model",
                "other_framework_default_model",
                "no_defaults",
            ],
        )

    def test_measurements_record_canonical_vram_fields_per_model_and_framework(self):
        from src.launchers.shared.services import vram_estimate

        with TemporaryDirectory() as folder:
            path = Path(folder) / "measurements.json"
            summary = {
                "peak_process_used_mb": 200.0,
                "peak_total_used_mb": 500.0,
                "samples": 4,
                "poll_pause_s": 0.1,
                "source": "test gpu counter",
                "stage_peaks": {"request": {"process_used_mb": 200.0}},
            }
            resources = {"ram": {"available_gib": 4.0}, "cpu": {"logical_cpus": 8}, "ssd": {"free_gib": 100.0}}
            vram_estimate.record_vram_measurement(
                "z/model",
                "sdcpp",
                "image",
                summary,
                load_peak_mb=100.0,
                request_peak_mb=200.0,
                build="vulkan",
                framework_version="sd-test",
                source="generate-run",
                source_kind="probe",
                execution_context={"platform": "test-platform"},
                resources=resources,
                path=path,
            )
            vram_estimate.record_vram_measurement("z/model", "comfyui", "image", process_peak_mb=300.0, path=path)
            rows = {row["framework"]: row for row in vram_estimate.read_vram_measurements(path=path)}
            self.assertEqual(rows["sdcpp"]["build"], "vulkan")
            self.assertEqual(rows["sdcpp"]["framework_version"], "sd-test")
            self.assertEqual(rows["sdcpp"]["process_peak_mb"], 200.0)
            self.assertEqual(rows["sdcpp"]["load_peak_mb"], 100.0)
            self.assertEqual(rows["sdcpp"]["request_peak_mb"], 200.0)
            self.assertEqual(rows["sdcpp"]["adapter_peak_mb"], 500.0)
            self.assertEqual(rows["sdcpp"]["samples"], 4)
            self.assertEqual(rows["sdcpp"]["source_kind"], "probe")
            self.assertEqual(rows["sdcpp"]["execution_context"], {"platform": "test-platform"})
            self.assertEqual(rows["sdcpp"]["summary"], summary)
            self.assertEqual(rows["sdcpp"]["resources"], resources)
            self.assertEqual(rows["comfyui"]["build"], "rocm")
            self.assertEqual(rows["comfyui"]["load_peak_mb"], None)
            self.assertEqual(rows["comfyui"]["process_peak_mb"], 300.0)
            self.assertEqual(
                set(rows["comfyui"]["resources"]), {"captured_at", "ram", "cpu", "ssd", "process", "limits"}
            )
            self.assertEqual(vram_estimate.read_measured_vram(path=path), {"z/model": 300.0})

    def test_standard_workbench_default_probe_owns_the_measurement_row(self):
        from src.launchers.shared.services import vram_estimate

        with TemporaryDirectory() as folder:
            path = Path(folder) / "measurements.json"
            vram_estimate.record_vram_measurement(
                "z/model",
                "sdcpp",
                "image",
                process_peak_mb=111.0,
                build="vulkan",
                source_kind="workbench_vram_default",
                path=path,
            )
            vram_estimate.record_vram_measurement(
                "z/model",
                "sdcpp",
                "image",
                process_peak_mb=222.0,
                build="vulkan",
                source_kind="image_backend_compare",
                path=path,
            )
            row = vram_estimate.read_vram_measurements(path=path)[0]
            self.assertEqual(row["process_peak_mb"], 111.0)
            self.assertEqual(row["source_kind"], "workbench_vram_default")

    def test_legacy_measurement_file_reads_as_load_records(self):
        from src.launchers.shared.services import vram_estimate

        with TemporaryDirectory() as folder:
            path = Path(folder) / "measurements.json"
            path.write_text('{"z/old": {"stage": "image", "vram_mb": 123.4}}', encoding="utf-8")
            rows = vram_estimate.read_vram_measurements(path=path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["framework"], "sdcpp")
        self.assertEqual(rows[0]["build"], "vulkan")
        self.assertEqual(rows[0]["load_peak_mb"], 123.4)
        self.assertEqual(rows[0]["source"], "legacy")

    def test_unknown_framework_merges_into_measured_stage(self):
        from src.launchers.shared.services import vram_estimate

        with TemporaryDirectory() as folder:
            path = Path(folder) / "measurements.json"
            path.write_text(
                '{"schema": 3, "records": {"z/asr": {'
                '"audiocpp": {"vulkan": {"asr": {"load_mb": 0.0, "load_source": "run", '
                '"generate_peak_mb": 12.0, "updated": "2026-12-17T00:00:00+00:00"}}}, '
                '"unknown": {"unknown": {"asr": {"load_mb": 23.0, "load_source": "legacy"}}}}}}',
                encoding="utf-8",
            )
            rows = vram_estimate.read_vram_measurements(path=path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["framework"], "audiocpp")
        self.assertEqual(rows[0]["load_peak_mb"], 0.0)
        self.assertEqual(rows[0]["source"], "run")
        self.assertEqual(rows[0]["process_peak_mb"], 12.0)
        self.assertEqual(rows[0]["request_peak_mb"], 12.0)

    def test_models_use_backend_stage_groups_and_relative_file_paths(self):
        rows = models_view.model_rows()
        groups = ui_metadata.ui_metadata()["model_groups"]
        group_ids = [group["id"] for group in groups]
        self.assertEqual(group_ids, ["asr", "llm", "image", "tts", "videogen", "modifiers"])
        self.assertEqual(
            [group["title"] for group in groups],
            [
                "Models: ASR",
                "Models: LLM: Chat",
                "Models: Image",
                "Models: TTS",
                "Models: Video",
                "Models: Modifiers and helpers",
            ],
        )
        self.assertTrue(all(row["group"] in group_ids for row in rows))
        chat = next(row for row in rows if row["category"] == "llm-chat")
        self.assertEqual(chat["group"], "llm")
        self.assertTrue(chat["files"])
        self.assertTrue(chat["files"][0].startswith("llm/chat_models/"))
        media_group = next(group for group in groups if group["id"] == "image")
        self.assertTrue(media_group["media_columns"])
        self.assertFalse(next(group for group in groups if group["id"] == "llm")["media_columns"])
        from src.launchers.shared.services.service_lifecycle import stage_for_category

        for row in rows:
            stage = stage_for_category(row["category"])
            self.assertIsNotNone(stage, row["id"])
            for file_path in row["files"]:
                self.assertEqual(file_path.split("/", 1)[0], stage, (row["id"], file_path))

    def test_asr_models_expose_profile_frameworks_and_model_folders(self):
        rows = models_view.model_rows()
        by_id = {row["id"]: row for row in rows}
        self.assertEqual(
            by_id["asr/cohere-transcribe-2.0-q8_0/cohere-transcribe-2.0-q8_0.gguf"]["frameworks"], ["audiocpp"]
        )
        self.assertEqual(by_id["asr/silero-vad/silero_vad_16k.safetensors"]["frameworks"], ["audiocpp"])
        self.assertEqual(by_id["asr/qwen3-asr-1.7b-q8_0"]["frameworks"], ["llamacpp"])
        self.assertEqual(by_id["asr/qwen3-asr-0.6b-q8_0"]["frameworks"], ["speechcpp"])
        self.assertEqual(by_id["asr/large-v3-turbo-q5_0/ggml-large-v3-turbo-q5_0.bin"]["frameworks"], ["whispercpp"])
        asr_rows = [row for row in rows if row["category"] == "asr"]
        self.assertTrue(all(row["frameworks"] for row in asr_rows))
        llm_rows = [row for row in rows if row["category"].startswith("llm-")]
        self.assertTrue(llm_rows)
        self.assertTrue(all(not row["frameworks"] for row in llm_rows))
        for row in asr_rows:
            for file_path in row["files"]:
                parts = file_path.split("/")
                self.assertEqual(parts[0], "asr")
                self.assertNotIn(parts[1], {"audiocpp", "llamacpp", "parakeetcpp", "speechcpp", "whispercpp"})

    def test_models_merge_package_members_and_keep_singles_unmerged(self):
        from src.config.models.packages import ModelPackage

        with TemporaryDirectory() as folder:
            base = Path(folder)
            first, second, single = base / "first.bin", base / "second.bin", base / "single.bin"
            first.write_bytes(b"x" * (300 * 1024))
            second.write_bytes(b"y" * (512 * 1024))
            single.write_bytes(b"z" * (64 * 1024))
            models = [
                SimpleNamespace(
                    label="z/first", group="z", category="image", path=first, filename="first.bin", notes=""
                ),
                SimpleNamespace(
                    label="z/second", group="z", category="image", path=second, filename="second.bin", notes=""
                ),
                SimpleNamespace(
                    label="z/single", group="z", category="image", path=single, filename="single.bin", notes=""
                ),
            ]
            package = ModelPackage("z/bundle", "image", ("z/first", "z/second"))
            rows = models_view.model_rows(
                models=models, packages=(package,), measured_reader=lambda: {"z/bundle": 500.0}
            )
            merged = [row for row in rows if row["media"]]
            unmerged = [row for row in rows if not row["media"]]
            self.assertEqual([row["id"] for row in merged], ["z/bundle"])
            self.assertEqual([row["id"] for row in unmerged], ["z/single"])
            self.assertEqual(merged[0]["components"], ["z/first", "z/second"])
            self.assertTrue(merged[0]["installed"])
            self.assertTrue(merged[0]["media"])
            self.assertIsNotNone(merged[0]["datetime"])
            self.assertEqual(merged[0]["size_bytes"], 812 * 1024)
            self.assertEqual(merged[0]["estimated_vram_mb"], 0.8)
            self.assertEqual(merged[0]["real_vram_mb"], 500.0)
            self.assertIsNone(merged[0]["filename"])
            self.assertFalse(unmerged[0]["media"])
            self.assertIsNone(unmerged[0]["text_encoder_vram_mb"])
            self.assertIsNone(unmerged[0]["diffusion_vram_mb"])
            self.assertIsNotNone(unmerged[0]["datetime"])
            ignored = ModelPackage("z/ignored", "image", ("z/first", "z/second"), vram_ignore=("z/second",))
            phased = ModelPackage(
                "z/phased", "image", ("z/first", "z/second"), vram_phases=(("z/first",), ("z/second",))
            )
            rows = models_view.model_rows(models=models, packages=(ignored, phased), measured_reader=lambda: {})
            by_id = {row["id"]: row for row in rows}
            self.assertEqual(by_id["z/ignored"]["estimated_vram_mb"], 0.3)
            self.assertEqual(by_id["z/phased"]["estimated_vram_mb"], 0.5)
            self.assertEqual(by_id["z/ignored"]["notes"], "")

    def test_measurement_rows_keep_windows_and_linux_apart(self):
        rows = models_view.measurement_rows(
            [
                {
                    "model_id": "z/model",
                    "framework": "llamacpp",
                    "stage": "llm",
                    "platform": "windows",
                    "process_peak_mb": 100.0,
                    "updated": "2026-12-29T00:00:00+00:00",
                },
                {
                    "model_id": "z/model",
                    "framework": "llamacpp",
                    "stage": "llm",
                    "platform": "linux",
                    "process_peak_mb": 90.0,
                    "updated": "2026-12-30T00:00:00+00:00",
                },
            ]
        )
        self.assertEqual(sorted(row["platform"] for row in rows), ["linux", "windows"])

    def test_llm_test_rows_read_latest_decode_and_prefill_reports(self):
        import json

        with TemporaryDirectory() as folder:
            base = Path(folder)
            coding_root = base / "inference_engines" / "benchmark_coding_engines" / "unreviewed"
            old_report = coding_root / "2026-12-27" / "1798411569920790100" / "artifacts" / "report.json"
            new_report = coding_root / "2026-12-30" / "1798663438422082900" / "artifacts" / "report.json"
            payload: dict[str, Any] = {
                "name": "llm/benchmark_coding_engines",
                "settings": {
                    "arguments": {"profile": "qwen4", "context": "prefix"},
                    "execution_context": {"platform": WINDOWS_PLATFORM},
                },
                "results": [
                    {
                        "engine": "llamacpp",
                        "model": "Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf",
                        "features": "build vulkan; profile qwen4",
                        "decode_tokens_per_second": 24.5,
                        "cold_prefill_tokens_per_second": 219.7,
                        "ttft_seconds": 0.102,
                        "prompt_tokens": 3056.0,
                        "samples": 3,
                    }
                ],
            }
            new_payload = {
                **payload,
                "results": [
                    {
                        **payload["results"][0],
                        "decode_tokens_per_second": 44.5,
                        "cold_prefill_tokens_per_second": 951.8,
                        "ttft_seconds": 0.087,
                        "samples": 6,
                    }
                ],
            }
            for report, data in ((old_report, payload), (new_report, new_payload)):
                report.parent.mkdir(parents=True)
                report.write_text(json.dumps(data), encoding="utf-8")
            inference = (
                base
                / "llm"
                / "benchmark_inference_engines"
                / "unreviewed"
                / "1793680110201374500"
                / "artifacts"
                / "report.json"
            )
            inference.parent.mkdir(parents=True)
            inference.write_text(
                json.dumps(
                    {
                        "name": "llm/benchmark_inference_engines",
                        "results": [
                            {
                                "engine": "avalon",
                                "model": "C:\\weights\\Swift-IQ2_XS.gguf",
                                "identifier": "avalon/swift-iq2-xs",
                                "backend": "avalon",
                                "settings": {"ctx_size": "65536"},
                                "decode_tokens_per_second": 12.852,
                                "prefill_tokens_per_second": 18.366,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            rows = models_view.llm_test_rows(root=base)
        by_model = {row["model"]: row for row in rows}
        self.assertEqual(sorted(by_model), ["Qwen4-35B-A3B-UD-IQ4_XS.gguf", "Swift-IQ2_XS.gguf"])
        qwen = by_model["Qwen4-35B-A3B-UD-IQ4_XS.gguf"]
        self.assertEqual(qwen["framework"], "llama.cpp")
        self.assertEqual(qwen["platform"], "windows")
        self.assertEqual(qwen["build"], "vulkan")
        self.assertEqual(qwen["profile"], "qwen4")
        self.assertEqual(qwen["context"], "prefix")
        self.assertEqual(qwen["decode"], 44.5)
        self.assertEqual(qwen["prefill"], 951.8)
        self.assertEqual(qwen["ttft"], 0.087)
        self.assertEqual(qwen["prompt"], 3056.0)
        self.assertEqual(qwen["samples"], 6)
        self.assertEqual(qwen["date"], "2026-12-30")
        avalon = by_model["Swift-IQ2_XS.gguf"]
        self.assertEqual(avalon["framework"], "Avalon")
        self.assertEqual(avalon["platform"], "-")
        self.assertEqual(avalon["build"], "avalon")
        self.assertEqual(avalon["context"], "65536")
        self.assertEqual(avalon["decode"], 12.9)
        self.assertEqual(avalon["prefill"], 18.4)

    def test_media_packages_need_two_primary_components(self):
        from src.config.models.packages import PACKAGES, is_media_package, media_member_group

        packages = {package.id: package for package in PACKAGES}
        self.assertTrue(is_media_package(packages["videogen/ltx-2.5"]))
        self.assertTrue(is_media_package(packages["image/flux3-klein"]))
        self.assertFalse(is_media_package(packages["llm/coding_models/Qwen4-35B-A3B"]))
        self.assertFalse(is_media_package(packages["llm/multilingual_models/gemma-4-E4B"]))
        self.assertFalse(is_media_package(packages["asr/qwen3-asr-0.6b-q8_0"]))
        self.assertFalse(is_media_package(packages["asr/parakeet-tdt-0.6b-v3-q8_0"]))
        self.assertEqual(media_member_group("videogen/clip/gemma4-12b-with-proj-ltx-2.5-Q5_K_M.gguf"), "text_encoder")
        self.assertEqual(media_member_group("videogen/unet/ltx-2.5-22b-distilled-UD-Q4_K_XL.gguf"), "diffusion")
        self.assertEqual(media_member_group("image/Qwen3-VL-4B-Instruct-UD-Q4_K_XL.gguf"), "text_encoder")
        self.assertEqual(media_member_group("image/flux-3-image-klein-UD-Q4_K_XL.gguf"), "diffusion")
        self.assertEqual(media_member_group("image/mmproj-qwen3vl-8b-it-q8_0.gguf"), "text_encoder")
        self.assertEqual(media_member_group("image/flux2-vae.safetensors"), "diffusion")

    def test_sidecar_package_stays_unmerged(self):
        from src.config.models.packages import ModelPackage

        with TemporaryDirectory() as folder:
            base = Path(folder)
            main, sidecar = base / "main.gguf", base / "main-mmproj.gguf"
            main.write_bytes(b"x" * 1024)
            sidecar.write_bytes(b"y" * 1024)
            models = [
                SimpleNamespace(
                    label="z/main", group="z", category="llm-coding", path=main, filename="main.gguf", notes=""
                ),
                SimpleNamespace(
                    label="z/main-mmproj",
                    group="z",
                    category="llm-coding",
                    path=sidecar,
                    filename="main-mmproj.gguf",
                    notes="",
                ),
            ]
            package = ModelPackage("z/main-package", "llm-coding", ("z/main", "z/main-mmproj"))
            rows = models_view.model_rows(models=models, packages=(package,), measured_reader=lambda: {})
        self.assertEqual([row["id"] for row in rows], ["z/main-package"])
        self.assertFalse(rows[0]["media"])
        self.assertEqual(rows[0]["components"], ["z/main", "z/main-mmproj"])

    def test_catalog_packages_reference_catalog_labels_and_categories(self):
        from src.config.models import api as model_cfg
        from src.config.models.catalog import CATEGORIES
        from src.config.models.packages import CPU_ONLY_MODELS, PACKAGES

        labels = {model.label for model in model_cfg.MODELS}
        self.assertTrue(labels >= CPU_ONLY_MODELS)
        for package in PACKAGES:
            self.assertTrue(all(model_cfg.get(label).filename for label in package.members), package.id)
        self.assertEqual(len({package.id for package in PACKAGES}), len(PACKAGES))
        for package in PACKAGES:
            self.assertIn(package.category, CATEGORIES)
            self.assertGreaterEqual(len(package.members), 2)
            self.assertTrue(set(package.members) <= labels, package.id)
            self.assertNotIn(package.id, labels)
            self.assertTrue(set(package.vram_ignore) <= set(package.members), package.id)
            for phase in package.vram_phases:
                self.assertTrue(set(phase) <= set(package.members), package.id)
            self.assertTrue({label for label, _ in package.vram_cpu_moe} <= set(package.members), package.id)

    def test_nova_package_estimate_covers_all_model_files(self):
        from src.config.models.packages import PACKAGES, package_for_member

        package = next(item for item in PACKAGES if item.id == "image/nova3d-xl")
        self.assertEqual(package.vram_ignore, ())
        self.assertEqual(len(package.members), 4)
        self.assertEqual(package_for_member("image/nova3DCGXL_ilV90_q4_K.gguf"), "image/nova3d-xl")
        self.assertEqual(package_for_member("image/flux-3-image-klein-UD-Q4_K_XL.gguf"), "image/flux3-klein")
        self.assertEqual(package_for_member("image/qwen-image-2.1-turbo-Q4_K_M.gguf"), "image/qwen-image-2-1")

    def test_qwen4_kv_cache_counts_full_attention_layers_only(self):
        from src.launchers.shared.services.vram_estimate import _kv_cache_mib

        metadata = {
            "general.architecture": "qwen4exp",
            "qwen4exp.block_count": 8,
            "qwen4exp.attention.head_count_kv": 2,
            "qwen4exp.attention.key_length": 256,
            "qwen4exp.attention.value_length": 256,
            "qwen4exp.full_attention_interval": 4,
        }
        self.assertEqual(_kv_cache_mib(metadata, 1024, 1.0), 2.0)

    def test_models_mark_modifiers_separately_from_models(self):
        with TemporaryDirectory() as folder:
            weights = Path(folder) / "lora.bin"
            weights.write_bytes(b"x" * 16)
            model = SimpleNamespace(
                label="z/lora", group="z", category="image", path=weights, filename="lora/lora.bin", notes=""
            )
            rows = models_view.model_rows(models=[model], packages=(), measured_reader=lambda: {})
        self.assertTrue(rows[0]["modifier"])
        self.assertIsNone(rows[0]["components"])
        self.assertFalse(rows[0]["media"])
        self.assertEqual(rows[0]["filename"], "lora.bin")


if __name__ == "__main__":
    unittest.main()
