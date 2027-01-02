"""The sd.cpp comparison body carries the shared defaults in its native extra-args form."""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from src.benchmarks.media_inputs.sdcpp import image_mode_compare
from src.benchmarks.media_inputs.sdcpp import sdcpp_backend_compare as compare
from src.benchmarks.shared.paths import RunPaths
from src.config import launcher_speech as speech_cfg
from src.launchers.shared.services import vram_estimate
from src.tests.shared.paths import CasePaths


class SdcppBackendCompareTests(unittest.TestCase):
    def test_the_request_body_carries_the_shared_defaults(self):
        defaults = speech_cfg.SDCPP_REQUEST_DEFAULTS
        body = compare.request_body("a cabin")
        self.assertEqual(body["size"], f"{defaults['width']}x{defaults['height']}")
        self.assertIn("a cabin", body["prompt"])
        native = json.loads(body["prompt"].split("<sd_cpp_extra_args>")[1].split("</sd_cpp_extra_args>")[0])
        self.assertEqual(native["negative_prompt"], defaults.get("negative_prompt", ""))
        self.assertEqual(native["clip_skip"], defaults["clip_skip"])
        self.assertEqual(native["sample_params"]["sample_steps"], defaults["steps"])
        self.assertEqual(native["sample_params"]["guidance"]["txt_cfg"], defaults["cfg_scale"])

    def test_image_mode_body_carries_init_image_and_strength(self):
        init_image = "data:image/png;base64,AA=="
        body = image_mode_compare._mode_body(init_image, "a cabin")
        native = json.loads(body["prompt"].split("<sd_cpp_extra_args>")[1].split("</sd_cpp_extra_args>")[0])
        self.assertEqual(native["init_image"], init_image)
        self.assertEqual(native["strength"], image_mode_compare.STRENGTH)

    def test_generation_record_source_points_to_comparison_report(self):
        with CasePaths(__file__).temporary_directory() as folder:
            output = RunPaths(Path(folder) / "run" / "comfyui")
            output.create()
            store = Path(folder) / "measurements.json"
            host = {"runner": {"whole_run": {"process_rss_bytes": {"maximum": 4096}}}}
            (output.artifacts / "resources.json").write_text(
                json.dumps(
                    {
                        "vram": {
                            "adapter": {"source": "test counter"},
                            "backends": {"gpu": {"processes": [{"peak_process_used_mb": 123.0, "samples": 4}]}},
                        },
                        "host": host,
                    }
                ),
                encoding="utf-8",
            )
            compare._record_generation(output, ("z/model", "comfyui", "rocm"), store_path=store)
            rows = vram_estimate.read_vram_measurements(path=store)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["framework"], "comfyui")
        self.assertEqual(rows[0]["build"], "rocm")
        self.assertEqual(rows[0]["process_peak_mb"], 123.0)
        self.assertEqual(rows[0]["request_peak_mb"], 123.0)
        self.assertEqual(rows[0]["samples"], 4)
        self.assertEqual(rows[0]["resources"], host)
        self.assertEqual(rows[0]["source"], str(output.root.parent / "artifacts" / "report.json"))
        self.assertEqual(rows[0]["source_kind"], "image_backend_compare")

    def test_generation_record_keeps_adapter_peak_when_process_counter_is_missing(self):
        with CasePaths(__file__).temporary_directory() as folder:
            output = RunPaths(Path(folder) / "run" / "vulkan")
            output.create()
            store = Path(folder) / "measurements.json"
            (output.artifacts / "resources.json").write_text(
                json.dumps(
                    {
                        "vram": {
                            "adapter": {"peak_total_used_mb": 4321.5, "source": "test counter"},
                            "backends": {"gpu": {"processes": [{"peak_process_used_mb": None, "samples": 3}]}},
                        },
                        "host": {"ram": {}},
                    }
                ),
                encoding="utf-8",
            )
            compare._record_generation(output, ("z/model", "sdcpp", "vulkan"), store_path=store)
            rows = vram_estimate.read_vram_measurements(path=store)
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["process_peak_mb"])
        self.assertEqual(rows[0]["adapter_peak_mb"], 4321.5)
        self.assertEqual(rows[0]["samples"], 3)


class _FakeVram:
    def __enter__(self):
        return SimpleNamespace(stage="startup")

    def __exit__(self, *_args):
        return False


class WarmupBudgetTests(unittest.TestCase):
    def test_a_blown_warmup_budget_fails_before_measured_repetitions(self):
        measured_calls: list[tuple[object, ...]] = []

        def measured(*args: object) -> dict[str, object]:
            measured_calls.append(args)
            return {"seconds": 1.0}

        with CasePaths(__file__).temporary_directory() as folder:
            output = RunPaths(Path(folder))
            output.create()
            result = compare.run_cli_arm(
                "rocm",
                output,
                {},
                lambda seed, path, vram: {"seconds": 999.0},
                measured,
                warmup_budget_seconds=10.0,
                resource_factory=lambda *_args: _FakeVram(),
            )
        self.assertEqual(measured_calls, [])
        self.assertEqual(result["status"], "failed")
        self.assertIn("probe took", result["error"])


class ResumeTests(unittest.TestCase):
    def test_completed_arms_are_reused_and_missing_arms_still_run(self):
        with CasePaths(__file__).temporary_directory() as folder:
            output = RunPaths(Path(folder) / "run")
            output.create()
            kept = output.root / "vulkan"
            kept_artifacts = kept / "artifacts"
            kept_artifacts.mkdir(parents=True)
            (kept_artifacts / "results.json").write_text(
                json.dumps({"build": "vulkan", "status": "completed", "median_seconds": 42.0}), encoding="utf-8"
            )
            calls: list[str] = []

            def fake_run(name):
                def run(_folder):
                    calls.append(name)
                    return {"build": name, "status": "completed"}

                return run

            compare.run_named_arms(
                output,
                "test/compare",
                "image",
                {},
                [("vulkan", fake_run("vulkan")), ("rocm", fake_run("rocm"))],
                resume=True,
            )
            self.assertEqual(calls, ["rocm"])


if __name__ == "__main__":
    unittest.main()
