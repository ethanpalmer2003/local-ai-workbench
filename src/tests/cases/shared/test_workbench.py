"""The workbench dashboard reads existing owners and refuses paths outside its roots."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any, cast

from src.config import launcher_base as base_cfg
from src.config import launcher_profiles as profile_cfg
from src.config import project_config
from src.launchers import launch_all
from src.launchers.shared import log_evidence
from src.launchers.shared.services import service_lifecycle
from src.launchers.speech.asr.shared import stages as speech_stages
from src.launchers.workbench import endpoints, ui_links, ui_metadata
from src.launchers.workbench.views import documents, evidence_view, models_view, service_view, status_view


class WorkbenchApiTests(unittest.TestCase):
    def test_workbench_launch_mode_reads_overlay_and_falls_back_to_console(self):
        from unittest import mock

        from src.config import launcher_base

        self.assertEqual(launcher_base.WORKBENCH.launch_mode, launcher_base.WorkbenchLaunchMode.CONSOLE)
        with mock.patch("src.config.local_overlay.setting", return_value="headless"):
            self.assertEqual(launcher_base._workbench_launch_mode(), launcher_base.WorkbenchLaunchMode.HEADLESS)
        with mock.patch("src.config.local_overlay.setting", return_value="invalid"):
            self.assertEqual(launcher_base._workbench_launch_mode(), launcher_base.WorkbenchLaunchMode.CONSOLE)

    def test_code_review_counts_files_classes_and_functions_by_type_and_section(self):
        from src.launchers.workbench.views import code_review

        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "sample.py").write_text(
                "class A:\n    def method(self):\n        pass\n\ndef top():\n    pass\n", encoding="utf-8"
            )
            (root / "notes.md").write_text("# Notes\n\nText.\n", encoding="utf-8")
            payload = code_review.rows(root=root)
        self.assertEqual(payload["totals"], {"files": 2, "all_files": 2, "lines": 9, "classes": 1, "functions": 2})
        by_type = {row["type"]: row for row in payload["by_type"]}
        self.assertEqual(by_type["py"]["classes"], 1)
        self.assertEqual(by_type["py"]["functions"], 2)
        self.assertEqual(by_type["md"]["functions"], 0)
        self.assertEqual(sum(row["files"] for row in payload["by_type"]), 2)
        self.assertEqual(sum(row["files"] for row in payload["by_section"]), 2)
        self.assertEqual(payload["totals"]["all_files"], 2)
        self.assertEqual(sum(row["files"] for row in payload["by_area"]), 2)
        self.assertEqual(payload["by_area"][0]["area"], "root")

    def test_speech_and_chat_catalog_choices_are_alphabetical(self):
        from unittest.mock import patch

        from src.launchers.llamacpp import chat_models
        from src.launchers.speech.asr.shared import practice_asr, practice_models

        backend = SimpleNamespace(command=lambda: ["missing"])
        target = "src.launchers.speech.asr.shared.practice_asr.selector.backend"
        with patch(target, return_value=backend):
            rows = practice_asr.asr_models()
        self.assertTrue(all(row["port"] for row in rows))
        self.assertEqual({row["id"]: row["port"] for row in rows}["audiocpp-cohere2"], 8901)
        asr_keys = [(row["framework"].casefold(), row["label"].casefold()) for row in rows]
        self.assertEqual(asr_keys, sorted(asr_keys))
        tts_labels = [str(row["label"]).casefold() for row in practice_models.tts_models()]
        self.assertEqual(tts_labels, sorted(tts_labels))
        llm_labels = [str(row["label"]).casefold() for row in chat_models.catalog()]
        self.assertEqual(llm_labels, sorted(llm_labels))

    def test_speech_asr_catalog_marks_rows_unavailable_when_a_framework_is_missing(self):
        from unittest.mock import patch

        from src.launchers.speech.asr.shared import practice_asr

        def missing():
            raise FileNotFoundError("llama-server")

        backend = SimpleNamespace(command=missing)
        target = "src.launchers.speech.asr.shared.practice_asr.selector.backend"
        with patch(target, return_value=backend):
            rows = practice_asr.asr_models()
        self.assertTrue(rows)
        self.assertFalse(any(row["available"] for row in rows))

    def test_document_review_lists_tracked_markdown_with_text_and_roles(self):
        payload = cast(dict[str, Any], documents.rows())
        rows = payload["documents"]
        summary = payload["summary"]
        by_path = {row["path"]: row for row in rows}
        self.assertEqual(summary["total"], len(rows))
        self.assertEqual(summary["lines"], sum(row["lines"] for row in rows))
        self.assertEqual(summary["words"], sum(row["words"] for row in rows))
        self.assertIn("README.md", by_path)
        self.assertEqual(by_path["README.md"]["role"], "hub")
        self.assertEqual(by_path["README.md"]["title"], "README.md")
        self.assertEqual(by_path["README.md"]["reader"], "markdown")
        yaml_path = "src/config/shared/inference_engines.yaml"
        self.assertEqual(by_path[yaml_path]["title"], "shared/inference_engines.yaml")
        self.assertEqual(by_path[yaml_path]["reader"], "yaml")
        nested = "src/launchers/workbench/README.md"
        self.assertEqual(by_path[nested]["title"], "workbench/README.md")
        self.assertEqual(by_path["README.md"]["category"], "readme")
        self.assertEqual(by_path["src/benchmarks/MODEL-COMPARISONS.md"]["category"], "results")
        self.assertEqual(by_path["docs/GENERATED-BATCHES.md"]["category"], "generated")
        self.assertEqual(by_path["harness/COVERAGE.md"]["category"], "generated")
        self.assertEqual(by_path["harness/guard-launcher-scripts/DETAIL.md"]["role"], "component guide")
        self.assertEqual(by_path["harness/guard-launcher-scripts/DETAIL.md"]["category"], "guide")
        self.assertEqual(by_path[".pre-commit-config.yaml"]["category"], "yaml")
        self.assertEqual(by_path[".pre-commit-config.yaml"]["action"], "keep")
        self.assertGreater({item["id"]: item["count"] for item in payload["categories"]}["yaml"], 0)
        self.assertTrue(by_path["README.md"]["text"].startswith("#"))
        categories = {row["id"]: row for row in payload["categories"]}
        self.assertEqual(categories["all"]["count"], len(rows))
        self.assertEqual(categories["other"]["count"], 0)
        self.assertEqual(sum(row["count"] for key, row in categories.items() if key != "all"), len(rows))
        evaluation = payload["evaluation"]
        self.assertEqual(evaluation["keep"] + evaluation["review"], len(rows))
        self.assertIn("keep", {row["action"] for row in rows if row["category"] == "generated"})
        self.assertIn("keep", {row["action"] for row in rows if row["category"] == "results"})
        self.assertFalse(
            any(".agents/templates/" in path for pair in evaluation["merge_candidates"] for path in pair["documents"])
        )

    def test_engine_view_groups_all_yaml_engines_for_the_rx_7800_xt(self):
        from src.config.shared import inference_engines
        from src.launchers.workbench.views import engine_view

        payload = cast(dict[str, Any], engine_view.payload())
        self.assertEqual(payload["gpu"], "RX 7800 XT")
        self.assertEqual([group["id"] for group in payload["groups"]], list(engine_view.ENGINE_GROUPS))
        self.assertEqual(
            [group["title"] for group in payload["groups"]],
            [engine_view.ENGINE_GROUP_TITLES[group] for group in engine_view.ENGINE_GROUPS],
        )
        rows = {row["id"]: row for row in payload["engines"]}
        self.assertEqual(set(rows), {entry.engine for entry in inference_engines.engines(family="llm")})
        self.assertTrue(all("stars" in row for row in rows.values()))
        expected = {
            "Caldera": "7800xt",
            "Crimson": "7800xt",
            "Strata EXL3 fork (nasone32)": "7800xt",
            "Avalon": "gfx110x",
            "Loom": "gfx110x",
            "HRX llama.cpp build": "gfx110x",
            "hipfire": "gfx110x",
            "radiance": "gfx110x",
            "Carnelian": "rdna3",
            "Krater": "rdna3",
            "llama.cpp": "generic",
            "KoboldCpp": "generic",
            "Lemonade Server": "amd-general",
            "HRX": "amd-general",
            "PolyStrata": "generic",
            "Basalt": "other",
            "TensorRT-LLM": "other",
            "vllm-radiance": "other",
        }
        for name, group in expected.items():
            self.assertEqual(rows[name]["group"], group, name)
        self.assertTrue(all(row["group"] in engine_view.ENGINE_GROUPS for row in rows.values()))
        self.assertEqual(
            {row["id"] for row in rows.values() if row["group"] == "amd-general"}, {"HRX", "Lemonade Server"}
        )
        self.assertIn("llama.cpp", {row["id"] for row in rows.values() if row["group"] == "generic"})
        self.assertEqual(len([row for row in rows.values() if row["group"] == "generic"]), 10)
        self.assertTrue(all(isinstance(row["installed"], bool) for row in rows.values()))
        self.assertTrue(rows["llama.cpp"]["installed"])
        self.assertFalse(rows["Avalon"]["installed"])
        self.assertFalse(rows["RustingStrata"]["installed"])
        self.assertFalse(rows["Strata"]["installed"])
        self.assertFalse(rows["Loom"]["installed"])
        self.assertTrue(rows["Caldera"]["installed"])
        self.assertTrue(rows["PolyStrata"]["installed"])
        self.assertFalse(rows["hipfire"]["installed"])
        self.assertFalse(rows["HRX"]["installed"])
        self.assertTrue(rows["Caldera"]["moe_optimized"])
        self.assertIn("rx 7800 xt", rows["Caldera"]["targets"])
        self.assertEqual(rows["Caldera"]["status"], "working")
        self.assertEqual(rows["Caldera"]["focus"], "amd")
        self.assertIn("Basalt", rows["Caldera"]["model_format"])
        self.assertIn("caldera-models", " ".join(rows["Caldera"]["model_sources"]))

    def test_other_engine_view_groups_speech_and_media_engines_by_purpose(self):
        from src.launchers.workbench.views import engine_view

        payload = cast(dict[str, Any], engine_view.other_payload())
        groups = {group["id"]: group["title"] for group in payload["groups"]}
        self.assertEqual(groups, {"asr": "ASR", "tts": "TTS", "image": "Image", "videogen": "Video"})
        by_group = {
            group_id: sorted(row["id"] for row in payload["engines"] if row["group"] == group_id) for group_id in groups
        }
        self.assertEqual(len(by_group["asr"]), 6)
        self.assertEqual(by_group["tts"], ["AudioCpp"])
        self.assertEqual(by_group["image"], ["ComfyUI", "sd.cpp"])
        self.assertEqual(by_group["videogen"], ["ComfyUI", "sd.cpp"])
        rows = {(row["group"], row["id"]): row for row in payload["engines"]}
        self.assertEqual(rows[("asr", "AudioCpp")]["family"], "speech")
        self.assertEqual(rows[("tts", "AudioCpp")]["family"], "speech")
        self.assertEqual(rows[("image", "sd.cpp")]["family"], "media")
        self.assertTrue(all(row["family"] != "llm" for row in payload["engines"]))

    def test_models_report_install_and_category_order(self):
        with TemporaryDirectory() as folder:
            installed = Path(folder) / "active.gguf"
            installed.write_bytes(b"x" * 16)
            models = [
                SimpleNamespace(
                    label="z/active", group="z", category="llm-chat", path=installed, filename="active.gguf", notes=""
                ),
                SimpleNamespace(
                    label="a/missing",
                    group="a",
                    category="asr",
                    path=Path(folder) / "missing.gguf",
                    filename="missing.gguf",
                    notes="",
                ),
            ]
            rows = models_view.model_rows(models=models)
        self.assertEqual([row["id"] for row in rows], ["a/missing", "z/active"])
        self.assertTrue(rows[1]["installed"])
        self.assertEqual(rows[1]["size_bytes"], 16)
        self.assertIsNone(rows[0]["estimated_vram_mb"])
        self.assertIsNone(rows[0]["real_vram_mb"])
        self.assertIsNotNone(rows[1]["estimated_vram_mb"])
        self.assertIsNone(rows[1]["real_vram_mb"])
        self.assertFalse(rows[0]["modifier"])
        self.assertFalse(rows[1]["modifier"])
        self.assertFalse(rows[0]["installed"])
        self.assertNotIn("roles", rows[0])
        self.assertNotIn("in_use", rows[0])
        self.assertEqual(rows[0]["group"], "asr")
        self.assertEqual(rows[1]["group"], "llm")

    def test_models_sort_by_category_then_framework(self):
        def model(label, group, category):
            return SimpleNamespace(label=label, group=group, category=category, path=Path("x"), filename="x", notes="")

        models = [
            model("speech/both/audiocpp/tts-one", "audiocpp", "tts-multilingual"),
            model("speech/both/audiocpp/asr-one", "audiocpp", "asr"),
            model("zeta/llm-one", "zeta", "llm-coding"),
        ]
        rows = models_view.model_rows(models=models)
        self.assertEqual(
            [row["id"] for row in rows],
            ["speech/both/audiocpp/asr-one", "zeta/llm-one", "speech/both/audiocpp/tts-one"],
        )

    def test_recent_runs_filter_image_and_video_views(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "benchmarks"

            def run(case: str, folder: str, name: str, category: str) -> None:
                artifacts = root / case / "unreviewed" / folder / "artifacts"
                artifacts.mkdir(parents=True)
                (artifacts / "report.json").write_text(
                    json.dumps({"name": name, "status": "completed", "category": category}), encoding="utf-8"
                )

            run("media_inputs/comfyui", "1795578000000000001", "ComfyUI LTX 2.5 video benchmark", "videogen")
            run("media_inputs/sdcpp", "1795578000000000002", "sd.cpp image screen", "image")
            run("shared/reports", "1795578000000000003", "model-free suite", "probes")
            rows = evidence_view.recent_runs(roots=(root,), base_dir=base)
            video = evidence_view.recent_runs(view="videogen", roots=(root,), base_dir=base)
            images = evidence_view.recent_runs(view="images", roots=(root,), base_dir=base)
        by_name = {row["name"]: row for row in rows}
        self.assertEqual(set(by_name), {"ComfyUI LTX 2.5 video benchmark", "sd.cpp image screen", "model-free suite"})
        self.assertEqual(by_name["ComfyUI LTX 2.5 video benchmark"]["area"], "media-inputs")
        self.assertEqual(by_name["ComfyUI LTX 2.5 video benchmark"]["media"], "Video")
        self.assertEqual(by_name["sd.cpp image screen"]["media"], "Image")
        self.assertEqual(by_name["model-free suite"]["media"], "")
        self.assertEqual({row["name"] for row in video}, {"ComfyUI LTX 2.5 video benchmark"})
        self.assertEqual({row["name"] for row in images}, {"sd.cpp image screen"})
        self.assertTrue(all("views" not in row and "case" not in row for row in rows))

    def test_recent_runs_filter_by_content_and_media_types(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            test_root = base / "tests"
            bench_root = base / "benchmarks"

            def run(root: Path, case: str, folder_name: str, name: str, category: str) -> None:
                artifacts = root / case / "unreviewed" / folder_name / "artifacts"
                artifacts.mkdir(parents=True)
                (artifacts / "report.json").write_text(
                    json.dumps({"name": name, "status": "completed", "category": category}), encoding="utf-8"
                )

            run(test_root, "shared", "1795578000000000001", "model-free suite", "probes")
            run(test_root, "media_inputs/comfyui", "1795578000000000002", "ComfyUI LTX 2.5 video benchmark", "videogen")
            run(bench_root, "media_inputs/sdcpp", "1795578000000000003", "sd.cpp image screen", "image")
            roots = (test_root, bench_root)
            rows = evidence_view.recent_runs(roots=roots, base_dir=base)
            tests = evidence_view.recent_runs(content=("tests",), roots=roots, base_dir=base)
            benchmarks = evidence_view.recent_runs(content=("benchmarks",), roots=roots, base_dir=base)
            images = evidence_view.recent_runs(media=("images",), roots=roots, base_dir=base)
            videos = evidence_view.recent_runs(media=("videogen",), roots=roots, base_dir=base)
        self.assertEqual({row["name"]: row["content_type"] for row in rows}["model-free suite"], "tests")
        self.assertEqual({row["name"]: row["media_types"] for row in rows}["sd.cpp image screen"], ["images"])
        self.assertEqual({row["name"]: row["media"] for row in rows}["sd.cpp image screen"], "Image")
        self.assertEqual({row["name"]: row["area"] for row in rows}["sd.cpp image screen"], "media-inputs")
        self.assertEqual({row["name"] for row in tests}, {"model-free suite", "ComfyUI LTX 2.5 video benchmark"})
        self.assertEqual({row["name"] for row in benchmarks}, {"sd.cpp image screen"})
        self.assertEqual({row["name"] for row in images}, {"sd.cpp image screen"})
        self.assertEqual({row["name"] for row in videos}, {"ComfyUI LTX 2.5 video benchmark"})

    def test_open_webui_is_a_managed_optional_service(self):
        endpoint = endpoints.LISTENER_ENDPOINTS["openwebui"]
        self.assertEqual(endpoint.port, base_cfg.OPEN_WEBUI.port)
        self.assertIn("openwebui", launch_all.service_launches(include_disabled=True))
        self.assertNotIn("openwebui", launch_all.service_launches())
        row = next(item for item in ui_links.ui_links()["services"] if item["id"] == "openwebui")
        self.assertEqual(row["service"], "openwebui")
        self.assertEqual(row["proxy"], f"http://127.0.0.1:{endpoint.port}/")
        self.assertEqual(row["direct"], f"http://127.0.0.1:{endpoint.internal_port}/")
        self.assertEqual(ui_metadata.ui_metadata()["service_labels"]["openwebui"], "Open WebUI")

    def test_comfyui_is_a_configured_service_with_its_launch_path(self):
        endpoint = endpoints.SERVICE_ENDPOINTS["comfyui"]
        self.assertEqual(endpoint.port, base_cfg.COMFYUI_PORT)
        self.assertEqual(ui_metadata.SERVICE_BATS["comfyui"], "bin/windows/browser/comfyui/launch_comfyui.bat")

    def test_service_rows_use_their_ids_without_a_separate_label(self):
        from src.config.models.catalog import CATEGORIES

        rows = service_view._service_rows(
            listening=lambda *_args: {},
            ready_probe=lambda _item: False,
            loaded_probe=lambda item: True if item[0] == "polystrata" else None,
            framework_probe=lambda item: True if item[0] == "llamacpp" else None,
        )
        self.assertEqual([row["id"] for row in rows], list(endpoints.LISTENER_ENDPOINTS))
        loaded = {row["id"]: row["loaded"] for row in rows}
        self.assertEqual(loaded["polystrata"], True)
        self.assertIsNone(loaded["comfyui"])
        self.assertIsNone(loaded["koboldcpp"])
        kinds = {row["id"]: row["listener_kind"] for row in rows}
        self.assertEqual(kinds["asr"], "built")
        self.assertEqual(kinds["koboldcpp"], "proxy")
        self.assertEqual(kinds["llamacpp"], "proxy")
        framework = {row["id"]: row["framework_loaded"] for row in rows}
        self.assertTrue(framework["llamacpp"])
        self.assertIsNone(framework["comfyui"])
        self.assertIsNone(framework["koboldcpp"])
        self.assertTrue(all("label" not in row and "role" not in row for row in rows))
        from src.config.shared.framework_defaults import DEFAULT_FRAMEWORKS

        categories = {row["id"]: row["category"] for row in rows}
        self.assertEqual(categories["audiocpp"], ["asr", "tts", "tts-multilingual"])
        self.assertEqual(categories["sdcpp"], ["image"])
        self.assertEqual(
            categories["comfyui"],
            [category for category, framework in DEFAULT_FRAMEWORKS.items() if framework == "comfyui"],
        )
        self.assertEqual(categories["llamacpp"], ["llm-multilingual", "llm-chat", "llm-projector", "embedding"])
        self.assertEqual(categories["polystrata"], ["llm-coding"])
        self.assertEqual(categories["koboldcpp"], [])
        self.assertNotIn("strata", categories)
        self.assertEqual(categories["openwebui"], [])
        self.assertEqual(kinds["openwebui"], "proxy")
        self.assertTrue(all(set(row["category"]) <= set(CATEGORIES) for row in rows))

    def test_listening_pids_by_port_reads_a_generator_once(self):
        from src.shared import processes

        original = processes._listening_pids
        processes._listening_pids = lambda _targets: [("9931", "42")]
        try:
            rows = processes.listening_pids_by_port(port for port in (9931, 8080))
        finally:
            processes._listening_pids = original
        self.assertEqual(rows, {9931: [42], 8080: []})

    def test_service_endpoints_do_not_declare_their_own_categories(self):
        from src.config.models.catalog import CATEGORIES
        from src.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
        from src.launchers.workbench import endpoints

        self.assertTrue(set(DEFAULT_FRAMEWORKS) <= set(CATEGORIES))
        self.assertNotIn("category", endpoints.ServiceEndpoint.__dataclass_fields__)
        self.assertEqual(set(endpoints.SERVICE_ENDPOINTS), set(endpoints.ALL_SERVICE_ENDPOINTS))
        for service_id in endpoints.SERVICE_ENDPOINTS:
            categories = endpoints.service_categories(service_id)
            self.assertTrue(all(DEFAULT_FRAMEWORKS[category] == service_id for category in categories))
        for category, service_id in DEFAULT_FRAMEWORKS.items():
            if service_id is not None:
                self.assertIn(category, endpoints.service_categories(service_id))

    def test_ui_metadata_owns_stage_models_combinations_and_commands(self):
        ui = cast(dict[str, Any], ui_metadata.ui_metadata())
        self.assertEqual([row["id"] for row in ui["stages"]], ["asr", "llm", "image", "tts", "videogen"])
        self.assertEqual([row["title"] for row in ui["stages"]], ["ASR", "LLM: Chat", "Image", "TTS", "Video"])
        self.assertEqual([row["category"] for row in ui["stages"]], ["asr", "llm-chat", "image", "tts", "videogen"])
        self.assertEqual(
            [row["categories"] for row in ui["stages"]],
            [
                ["asr", "asr-multilingual"],
                ["llm-coding", "llm-multilingual", "llm-chat", "llm-projector", "embedding"],
                ["image"],
                ["tts", "tts-multilingual"],
                ["videogen"],
            ],
        )
        from src.config.shared.framework_defaults import DEFAULT_FRAMEWORKS

        rows = {row["id"]: row for row in ui["stages"]}
        self.assertEqual(rows["videogen"]["model"], profile_cfg.default_videogen_model())
        self.assertEqual(rows["videogen"]["framework"], DEFAULT_FRAMEWORKS["videogen"])
        self.assertEqual(rows["image"]["model"], base_cfg.SDCPP_SERVICE.model)
        self.assertEqual(rows["image"]["framework"], "sdcpp")
        self.assertEqual(rows["image"]["service_id"], "sdcpp")
        self.assertGreater(rows["asr"]["framework_options"], 1)
        self.assertEqual(rows["llm"]["framework_options"], 1)
        coding = {row["id"]: row for row in ui["coding"]}
        self.assertEqual([row["title"] for row in ui["coding"]], ["LLM: Dense coding", "LLM: MoE coding"])
        self.assertEqual([row["category"] for row in ui["coding"]], ["llm-coding-dense", "llm-coding-moe"])
        self.assertEqual(coding["llm-coding-moe"]["framework"], "polystrata")
        self.assertEqual(coding["llm-coding-moe"]["service_id"], "polystrata")
        self.assertEqual(coding["llm-coding-moe"]["mode"], "load-on-first")
        self.assertEqual(coding["llm-coding-moe"]["model"], "qwen4-35b-a3b-ud-iq4_xs")
        self.assertEqual(coding["llm-coding-moe"]["models"][0]["id"], "qwen4-35b-a3b-ud-iq4_xs")
        self.assertEqual(coding["llm-coding-dense"]["framework"], "llamacpp")
        multilingual = {row["title"]: row for row in ui["multilingual"]}
        self.assertEqual(set(multilingual), {"ASR: Multilingual", "LLM: Multilingual", "TTS: Multilingual"})
        self.assertEqual(multilingual["ASR: Multilingual"]["category"], "asr-multilingual")
        self.assertEqual(multilingual["LLM: Multilingual"]["category"], "llm-multilingual")
        self.assertEqual(multilingual["TTS: Multilingual"]["category"], "tts-multilingual")
        self.assertEqual(multilingual["TTS: Multilingual"]["framework"], "audiocpp")
        self.assertEqual(multilingual["LLM: Multilingual"]["framework"], "llamacpp")
        self.assertEqual(multilingual["ASR: Multilingual"]["framework"], "audiocpp")
        self.assertEqual(multilingual["ASR: Multilingual"]["framework_options"], rows["asr"]["framework_options"])
        self.assertEqual(multilingual["LLM: Multilingual"]["framework_options"], 1)
        self.assertEqual(multilingual["TTS: Multilingual"]["framework_options"], 1)
        self.assertGreaterEqual(len(multilingual["ASR: Multilingual"]["models"]), 1)
        self.assertTrue(all(row.get("framework") for row in multilingual["ASR: Multilingual"]["models"]))
        self.assertEqual(len(multilingual["LLM: Multilingual"]["models"]), 1)
        self.assertEqual(len(multilingual["TTS: Multilingual"]["models"]), 2)
        self.assertEqual([row["id"] for row in ui["listeners"]], ["koboldcpp", "openwebui"])
        self.assertEqual([row["title"] for row in ui["listeners"]], ["Interfaces: KoboldCpp", "Interfaces: Open WebUI"])
        self.assertEqual([row["framework"] for row in ui["listeners"]], ["koboldcpp", "openwebui"])
        self.assertEqual([row["model_state"] for row in ui["listeners"]], ["none", "none"])
        self.assertEqual(coding["llm-coding-dense"]["service_id"], "llamacpp")
        self.assertEqual(coding["llm-coding-dense"]["mode"], "load-on-first")
        self.assertEqual(coding["llm-coding-dense"]["model"], "Muse-Glimmer-1.5-30B-UD-IQ3_XXS")
        self.assertEqual(coding["llm-coding-dense"]["models"][0]["id"], "Muse-Glimmer-1.5-30B-UD-IQ3_XXS")
        self.assertEqual(ui["combinations"], sorted(speech_stages.COMBINATIONS, key=str.casefold))
        self.assertEqual(
            ui["stage_modes"],
            [{"id": mode, "title": service_lifecycle.MODE_TITLES[mode]} for mode in service_lifecycle.MODES],
        )
        self.assertEqual(rows["videogen"]["view"], "videogen")
        self.assertIn("bin/windows/browser/comfyui/launch_comfyui.bat", ui["commands"]["videogen"])
        self.assertEqual(ui["gateway_links"]["sdcpp"]["href"], "/gateway/sdcpp/")
        self.assertEqual(ui["gateway_links"]["audiocpp"]["href"], "/gateway/audiocpp/")
        self.assertEqual(ui["gateway_links"]["comfyui"]["href"], "/gateway/comfyui/")
        self.assertEqual(ui["gateway_links"]["comfyui"]["label"], "comfyui")
        self.assertNotIn("strata", ui["gateway_links"])
        self.assertNotIn("services", ui["commands"])
        self.assertEqual(ui["routes"]["practicelanguage"], "/practice/language/")
        self.assertEqual(ui["routes"]["testfullstack"], "/test/full-stack/")
        self.assertEqual(ui["routes"]["ttscompare"], "/tts/compare/")
        self.assertEqual(ui["image_models"], sorted(ui["image_models"], key=str.casefold))
        self.assertEqual(ui["image_samplers"], sorted(ui["image_samplers"], key=str.casefold))
        self.assertEqual(
            ui["nonlocal_providers"], sorted(ui["nonlocal_providers"], key=lambda row: row["label"].casefold())
        )
        links = cast(dict[str, list[dict[str, str]]], ui["links"])
        self.assertEqual([row["label"] for row in links["workbench"]], ["Kobold Lite", "UI: Llama"])
        service_ids = [row["id"] for row in links["services"]]
        self.assertEqual(len(service_ids), len(set(service_ids)))
        self.assertEqual(service_ids.count("openwebui"), 1)
        self.assertEqual(
            [row["label"] for row in links["services"]],
            sorted((row["label"] for row in links["services"]), key=str.casefold),
        )
        workbench = {row["id"]: row for row in links["workbench"]}
        services = {row["id"]: row for row in links["services"]}
        self.assertEqual(workbench["uillama"]["href"], "/ui/llama/")
        self.assertEqual(workbench["uillama"]["direct"], f"http://127.0.0.1:{base_cfg.WORKBENCH.port}/ui/llama/")
        self.assertEqual(workbench["kobold_lite"]["href"], "/gateway/koboldcpp/")
        self.assertEqual(workbench["kobold_lite"]["gateway"], "/gateway/koboldcpp/")
        self.assertEqual(workbench["kobold_lite"]["proxy"], "http://127.0.0.1:5001/")
        self.assertEqual(workbench["kobold_lite"]["direct"], "http://127.0.0.1:5002/")
        self.assertNotIn("practicelanguage", workbench)
        self.assertNotIn("testfullstack", workbench)
        self.assertNotIn("ttscompare", workbench)
        self.assertNotIn("settingsmodel", workbench)
        self.assertEqual(services["audiocpp"]["gateway"], "/gateway/audiocpp/")
        self.assertEqual(services["audiocpp"]["proxy"], "http://127.0.0.1:8888/")
        self.assertEqual(services["audiocpp"]["direct"], "http://127.0.0.1:8889/")
        self.assertEqual(services["sdcpp"]["gateway"], "/gateway/sdcpp/")
        self.assertEqual(services["sdcpp"]["proxy"], "http://127.0.0.1:1234/")
        self.assertEqual(services["sdcpp"]["direct"], "http://127.0.0.1:1235/")
        self.assertEqual(services["llamacpp"]["gateway"], "/gateway/llamacpp/")
        self.assertEqual(services["llamacpp"]["proxy"], f"http://127.0.0.1:{base_cfg.LLAMACPP_SERVICE.port}/")
        self.assertEqual(services["llamacpp"]["direct"], f"http://127.0.0.1:{base_cfg.LLAMACPP_SERVICE.internal_port}/")
        self.assertEqual(services["comfyui"]["gateway"], "/gateway/comfyui/")
        self.assertEqual(services["comfyui"]["direct"], f"http://127.0.0.1:{base_cfg.COMFYUI_INTERNAL_PORT}/")
        self.assertEqual(
            services["polystrata"]["proxy"], f"http://127.0.0.1:{endpoints.SERVICE_ENDPOINTS['polystrata'].port}/"
        )
        self.assertEqual(
            services["polystrata"]["direct"],
            f"http://127.0.0.1:{endpoints.SERVICE_ENDPOINTS['polystrata'].internal_port}/",
        )
        self.assertEqual(services["koboldcpp"]["gateway"], "/gateway/koboldcpp/")
        self.assertEqual(services["openwebui"]["service"], "openwebui")
        self.assertEqual(services["openwebui"]["gateway"], "/gateway/openwebui/")
        self.assertEqual(services["openwebui"]["proxy"], f"http://127.0.0.1:{base_cfg.OPEN_WEBUI.port}/")
        self.assertEqual(services["openwebui"]["direct"], f"http://127.0.0.1:{base_cfg.OPEN_WEBUI.internal_port}/")
        self.assertEqual(workbench["uillama"]["service"], "llamacpp")
        self.assertEqual(services["llamacpp"]["service"], "llamacpp")

    def test_recent_runs_reads_the_report_status(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "benchmarks"
            run = root / "case" / "unreviewed" / "1795578000000000000"
            artifacts = run / "artifacts"
            artifacts.mkdir(parents=True)
            (artifacts / "report.json").write_text(
                json.dumps({"name": "case", "status": "completed", "outcome": "unreviewed"}), encoding="utf-8"
            )
            rows = evidence_view.recent_runs(roots=(root,), base_dir=base)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "completed")
        self.assertEqual(rows[0]["area"], "case")
        self.assertEqual(rows[0]["media"], "")

    def test_recent_runs_derives_status_from_per_result_states(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "benchmarks"

            def run(name: str, payload: dict[str, object] | None) -> None:
                artifacts = root / "case" / "unreviewed" / name / "artifacts"
                artifacts.mkdir(parents=True)
                if payload is not None:
                    (artifacts / "report.json").write_text(json.dumps(payload), encoding="utf-8")

            run("1795578000000000001", {"name": "done", "results": [{"status": "completed"}]})
            run("1795578000000000002", {"name": "empty", "results": []})
            run("1795578000000000003", None)
            rows = evidence_view.recent_runs(roots=(root,), base_dir=base)
        by_id = {row["run_id"]: row["status"] for row in rows}
        self.assertEqual(by_id["1795578000000000001"], "completed")
        self.assertEqual(by_id["1795578000000000002"], "recorded")
        self.assertEqual(by_id["1795578000000000003"], "unrecorded")

    def test_recent_runs_returns_only_the_newest_within_the_limit(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "benchmarks"
            for index, name in enumerate(("1795578000000000001", "1795578000000000002", "1795578000000000003")):
                artifacts = root / "case" / "unreviewed" / name / "artifacts"
                artifacts.mkdir(parents=True)
                (artifacts / "report.json").write_text(
                    json.dumps({"name": f"case-{index}", "status": "completed"}), encoding="utf-8"
                )
                stamp = 1_700_000_000 + index * 100
                os.utime(root / "case" / "unreviewed" / name, (stamp, stamp))
            rows = evidence_view.recent_runs(2, roots=(root,), base_dir=base)
        self.assertEqual([row["run_id"] for row in rows], ["1795578000000000003", "1795578000000000002"])

    def test_log_tail_is_bounded_and_reads_test_and_benchmark_reports(self):
        from src.launchers.shared import log_evidence

        with TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "logs"
            root.mkdir()
            (root / "one.log").write_text("first\nsecond\nthird\n", encoding="utf-8")
            text = log_evidence.log_tail("logs/one.log", 2, roots=(root,), base_dir=base)
            nested = root / "shared" / "nested.log"
            nested.parent.mkdir()
            nested.write_text("nested\n", encoding="utf-8")
            rows = evidence_view.log_rows(roots=(root,), base_dir=base)
            with self.assertRaises(ValueError):
                log_evidence.log_tail("../outside.log", roots=(root,), base_dir=base)
            self.assertEqual(text, "second\nthird")
            self.assertEqual(set(rows[0]), {"path", "area", "media", "modified"})
            self.assertEqual(
                {row["path"]: row["area"] for row in rows}, {"logs/one.log": "", "logs/shared/nested.log": "shared"}
            )
            test_root = base / project_config.TEST_OUTPUT_DIR.parent.name / project_config.TEST_OUTPUT_DIR.name
            report = test_root / "probes/case/unreviewed/1795578000000000001/artifacts/report.json"
            report.parent.mkdir(parents=True)
            report.write_text('{"status": "completed"}', encoding="utf-8")
            original = log_evidence.EVIDENCE_READ_ROOTS
            log_evidence.EVIDENCE_READ_ROOTS = (test_root,)
            try:
                report_text = log_evidence.log_tail(report.relative_to(base).as_posix(), base_dir=base)
            finally:
                log_evidence.EVIDENCE_READ_ROOTS = original
            self.assertEqual(report_text, '{"status": "completed"}')

    def test_external_evidence_roots_keep_absolute_report_and_log_paths(self):
        with TemporaryDirectory() as folder, TemporaryDirectory() as data:
            base = Path(folder)
            external = Path(data)
            root = external / "benchmarks"
            artifacts = root / "case" / "unreviewed" / "1795578000000000001" / "artifacts"
            artifacts.mkdir(parents=True)
            report = artifacts / "report.json"
            report.write_text(json.dumps({"name": "case", "status": "completed"}), encoding="utf-8")
            rows = evidence_view.recent_runs(roots=(root,), base_dir=base)
            logs = evidence_view.log_rows(roots=(root / "case" / "unreviewed" / "1795578000000000001",), base_dir=base)
            text = log_evidence.log_tail(report.as_posix(), roots=(external,), base_dir=base)
        self.assertEqual(rows[0]["report"], report.as_posix())
        self.assertIn(report.as_posix(), {row["path"] for row in logs})
        self.assertEqual(text, '{"name": "case", "status": "completed"}')

    def test_status_uses_the_existing_sections(self):
        row = cast(models_view.ModelRow, cast(object, {"id": "a", "installed": True}))
        ram = {"total_bytes": 32 * 1024**3, "used_bytes": 8 * 1024**3, "available_bytes": 24 * 1024**3}
        mount = {"mounted": True, "mountable": True, "path": "/data"}
        seams = status_view.StatusSeams(
            services=lambda: [],
            models=lambda: [row],
            gpu=lambda: None,
            ram=cast(Any, lambda: ram),
            data_mount=cast(Any, lambda: mount),
        )
        payload = status_view.status(seams=seams)
        self.assertEqual(payload["models"], {"total": 1, "installed": 1})
        self.assertEqual(payload["services"], [])
        self.assertEqual(payload["ram"], ram)
        self.assertEqual(payload["data_mount"], mount)
        self.assertIn("workbench", payload)
