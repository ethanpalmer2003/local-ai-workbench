"""The workbench dashboard reads existing owners and refuses paths outside its roots."""

import json
import os
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any, cast

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.launchers import launch_all
from scripts.launchers.shared.services import service_lifecycle
from scripts.launchers.speech.asr.shared import stages as speech_stages
from scripts.launchers.workbench import actions, api, documents


class WorkbenchApiTests(unittest.TestCase):
    def test_code_review_counts_files_classes_and_functions_by_type_and_section(self):
        from scripts.launchers.workbench import code_review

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

        from scripts.launchers.llamacpp import chat_models
        from scripts.launchers.speech.asr.shared import practice_asr, practice_models

        backend = SimpleNamespace(command=lambda: ["missing"])
        target = "scripts.launchers.speech.asr.shared.practice_asr.selector.backend"
        with patch(target, return_value=backend):
            rows = practice_asr.asr_models()
        self.assertTrue(all(row["port"] for row in rows))
        self.assertEqual({row["id"]: row["port"] for row in rows}["audiocpp-cohere2"], 8901)
        asr_keys = [(row["framework"].casefold(), row["label"].casefold()) for row in rows]
        self.assertEqual(asr_keys, sorted(asr_keys))
        tts_labels = [str(row["label"]).casefold() for row in practice_models.tts_models()]
        self.assertEqual(tts_labels, sorted(tts_labels))
        llm_labels = [row["label"].casefold() for row in chat_models.catalog()]
        self.assertEqual(llm_labels, sorted(llm_labels))

    def test_document_review_lists_tracked_markdown_with_text_and_roles(self):
        payload = documents.rows()
        rows = payload["documents"]
        summary = payload["summary"]
        by_path = {row["path"]: row for row in rows}
        self.assertEqual(summary["total"], len(rows))
        self.assertEqual(summary["lines"], sum(row["lines"] for row in rows))
        self.assertEqual(summary["words"], sum(row["words"] for row in rows))
        self.assertIn("README.md", by_path)
        self.assertEqual(by_path["README.md"]["role"], "hub")
        self.assertEqual(by_path["README.md"]["category"], "readme")
        self.assertEqual(by_path["scripts/config/sdcpp/Q4-MEMORY.md"]["category"], "results")
        self.assertEqual(by_path["bat/GENERATED-BATCHES.md"]["category"], "generated")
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
            rows = api.model_rows(models=models)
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
        self.assertNotIn("group", rows[0])

    def test_models_sort_by_category_then_framework(self):
        def model(label, group, category):
            return SimpleNamespace(label=label, group=group, category=category, path=Path("x"), filename="x", notes="")

        models = [
            model("speech/both/audiocpp/tts-one", "audiocpp", "tts-multilingual"),
            model("speech/both/audiocpp/asr-one", "audiocpp", "asr"),
            model("zeta/llm-one", "zeta", "llm-coding"),
        ]
        rows = api.model_rows(models=models)
        self.assertEqual(
            [row["id"] for row in rows],
            ["speech/both/audiocpp/asr-one", "zeta/llm-one", "speech/both/audiocpp/tts-one"],
        )

    def test_recent_runs_filter_image_and_video_views(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "benchmarks"

            def run(case: str, folder: str, name: str) -> None:
                artifacts = root / case / "unreviewed" / folder / "artifacts"
                artifacts.mkdir(parents=True)
                (artifacts / "report.json").write_text(
                    json.dumps({"name": name, "status": "completed"}), encoding="utf-8"
                )

            run("media_inputs/comfyui", "1795578000000000001", "ComfyUI LTX 2.5 video benchmark")
            run("media_inputs/sdcpp", "1795578000000000002", "sd.cpp image screen")
            run("shared/reports", "1795578000000000003", "model-free suite")
            rows = api.recent_runs(roots=(root,), base_dir=base)
            video = api.recent_runs(view="videogen", roots=(root,), base_dir=base)
            images = api.recent_runs(view="images", roots=(root,), base_dir=base)
        self.assertEqual({row["name"] for row in video}, {"ComfyUI LTX 2.5 video benchmark"})
        self.assertEqual({row["name"] for row in images}, {"sd.cpp image screen"})
        self.assertTrue(all("views" not in row and "case" not in row for row in rows))

    def test_recent_runs_filter_by_content_and_media_types(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            test_root = base / "tests"
            bench_root = base / "benchmarks"

            def run(root: Path, case: str, folder_name: str, name: str) -> None:
                artifacts = root / case / "unreviewed" / folder_name / "artifacts"
                artifacts.mkdir(parents=True)
                (artifacts / "report.json").write_text(
                    json.dumps({"name": name, "status": "completed"}), encoding="utf-8"
                )

            run(test_root, "shared", "1795578000000000001", "model-free suite")
            run(test_root, "media_inputs/comfyui", "1795578000000000002", "ComfyUI LTX 2.5 video benchmark")
            run(bench_root, "media_inputs/sdcpp", "1795578000000000003", "sd.cpp image screen")
            roots = (test_root, bench_root)
            rows = api.recent_runs(roots=roots, base_dir=base)
            tests = api.recent_runs(content=("tests",), roots=roots, base_dir=base)
            benchmarks = api.recent_runs(content=("benchmarks",), roots=roots, base_dir=base)
            images = api.recent_runs(media=("images",), roots=roots, base_dir=base)
            videos = api.recent_runs(media=("videogen",), roots=roots, base_dir=base)
        self.assertEqual({row["name"]: row["content_type"] for row in rows}["model-free suite"], "tests")
        self.assertEqual({row["name"]: row["media_types"] for row in rows}["sd.cpp image screen"], ["images"])
        self.assertEqual({row["name"] for row in tests}, {"model-free suite", "ComfyUI LTX 2.5 video benchmark"})
        self.assertEqual({row["name"] for row in benchmarks}, {"sd.cpp image screen"})
        self.assertEqual({row["name"] for row in images}, {"sd.cpp image screen"})
        self.assertEqual({row["name"] for row in videos}, {"ComfyUI LTX 2.5 video benchmark"})

    def test_ui_metadata_exposes_evidence_filter_groups(self):
        filters = {group["id"]: group for group in api.ui_metadata()["evidence_filters"]}
        self.assertEqual(list(filters), ["content", "media"])
        self.assertEqual(filters["content"]["defaults"], ["benchmarks", "tests"])
        self.assertEqual({option["id"] for option in filters["content"]["options"]}, {"benchmarks", "tests", "logs"})
        self.assertEqual({option["label"] for option in filters["media"]["options"]}, {"Images", "Videos"})

    def test_open_webui_is_a_managed_optional_service(self):
        endpoint = api.LISTENER_ENDPOINTS["openwebui"]
        self.assertEqual(endpoint.port, base_cfg.OPEN_WEBUI.port)
        self.assertIn("openwebui", launch_all.service_launches(include_disabled=True))
        self.assertNotIn("openwebui", launch_all.service_launches())
        row = next(item for item in api.ui_links()["services"] if item["id"] == "openwebui")
        self.assertEqual(row["service"], "openwebui")
        self.assertEqual(row["direct"], f"http://127.0.0.1:{endpoint.port}/")
        self.assertEqual(api.ui_metadata()["service_labels"]["openwebui"], "Open WebUI")

    def test_comfyui_is_a_configured_service_with_its_launch_path(self):
        endpoint = api.SERVICE_ENDPOINTS["comfyui"]
        self.assertEqual(endpoint.port, base_cfg.COMFYUI_PORT)
        self.assertEqual(api.SERVICE_BATS["comfyui"], "bat/windows/browser/comfyui/launch_comfyui.bat")

    def test_service_rows_use_their_ids_without_a_separate_label(self):
        from scripts.config.models.catalog import CATEGORIES

        rows = api._service_rows(
            listening=lambda *_args: {},
            ready_probe=lambda _item: False,
            loaded_probe=lambda item: True if item[0] == "polystrata" else None,
            framework_probe=lambda item: True if item[0] == "llamacpp" else None,
        )
        self.assertEqual([row["id"] for row in rows], list(api.LISTENER_ENDPOINTS))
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
        categories = {row["id"]: row["category"] for row in rows}
        self.assertEqual(categories["audiocpp"], ["asr", "tts", "tts-multilingual"])
        self.assertEqual(categories["sdcpp"], ["image"])
        self.assertEqual(categories["comfyui"], ["videogen"])
        self.assertEqual(categories["llamacpp"], ["llm-multilingual", "llm-chat", "llm-projector", "embedding"])
        self.assertEqual(categories["polystrata"], ["llm-coding"])
        self.assertEqual(categories["koboldcpp"], [])
        self.assertNotIn("strata", categories)
        self.assertTrue(all(set(row["category"]) <= set(CATEGORIES) for row in rows))

    def test_listening_pids_by_port_reads_a_generator_once(self):
        from scripts.shared import processes

        original = processes._listening_pids
        processes._listening_pids = lambda _targets: [("9931", "42")]
        try:
            rows = processes.listening_pids_by_port(port for port in (9931, 8080))
        finally:
            processes._listening_pids = original
        self.assertEqual(rows, {9931: [42], 8080: []})

    def test_service_endpoints_do_not_declare_their_own_categories(self):
        from scripts.config.models.catalog import CATEGORIES
        from scripts.config.shared.framework_defaults import DEFAULT_FRAMEWORKS

        self.assertTrue(set(DEFAULT_FRAMEWORKS) <= set(CATEGORIES))
        self.assertNotIn("category", api.ServiceEndpoint.__dataclass_fields__)
        for service_id in api.SERVICE_ENDPOINTS:
            categories = api.service_categories(service_id)
            self.assertTrue(categories)
            self.assertTrue(all(DEFAULT_FRAMEWORKS[category] == service_id for category in categories))

    def test_ui_metadata_owns_stage_models_combinations_and_commands(self):
        ui = cast(dict[str, Any], api.ui_metadata())
        self.assertEqual([row["id"] for row in ui["stages"]], ["asr", "llm", "image", "tts", "videogen"])
        self.assertEqual([row["title"] for row in ui["stages"]], ["ASR", "LLM", "Image", "TTS", "Video"])
        self.assertEqual([row["category"] for row in ui["stages"]], ["asr", "llm-chat", "image", "tts", "videogen"])
        rows = {row["id"]: row for row in ui["stages"]}
        self.assertEqual(rows["videogen"]["model"], profile_cfg.default_videogen_model())
        self.assertEqual(rows["videogen"]["framework"], "comfyui")
        self.assertEqual(rows["image"]["model"], base_cfg.SDCPP_SERVICE.model)
        self.assertEqual(rows["image"]["framework"], "sdcpp")
        self.assertEqual(rows["image"]["service_id"], "sdcpp")
        self.assertGreater(rows["asr"]["framework_options"], 1)
        self.assertEqual(rows["llm"]["framework_options"], 1)
        coding = {row["id"]: row for row in ui["coding"]}
        self.assertEqual([row["title"] for row in ui["coding"]], ["Dense coding LLM", "MoE coding LLM"])
        self.assertEqual([row["category"] for row in ui["coding"]], ["llm-coding-dense", "llm-coding-moe"])
        self.assertEqual(coding["llm-coding-moe"]["framework"], "polystrata")
        self.assertEqual(coding["llm-coding-moe"]["service_id"], "polystrata")
        self.assertEqual(coding["llm-coding-moe"]["mode"], "load_on_first")
        self.assertEqual(coding["llm-coding-moe"]["model"], "qwen4-35b-a3b-ud-iq4_xs")
        self.assertEqual(coding["llm-coding-moe"]["models"][0]["id"], "qwen4-35b-a3b-ud-iq4_xs")
        self.assertEqual(coding["llm-coding-dense"]["framework"], "llamacpp")
        multilingual = {row["title"]: row for row in ui["multilingual"]}
        self.assertEqual(set(multilingual), {"Multilingual ASR", "Multilingual LLM", "Multilingual TTS"})
        self.assertEqual(multilingual["Multilingual ASR"]["category"], "asr-multilingual")
        self.assertEqual(multilingual["Multilingual LLM"]["category"], "llm-multilingual")
        self.assertEqual(multilingual["Multilingual TTS"]["category"], "tts-multilingual")
        self.assertEqual(multilingual["Multilingual TTS"]["framework"], "audiocpp")
        self.assertEqual(multilingual["Multilingual LLM"]["framework"], "llamacpp")
        self.assertEqual(multilingual["Multilingual ASR"]["framework"], "audiocpp")
        self.assertEqual(multilingual["Multilingual ASR"]["framework_options"], rows["asr"]["framework_options"])
        self.assertEqual(multilingual["Multilingual LLM"]["framework_options"], 1)
        self.assertEqual(multilingual["Multilingual TTS"]["framework_options"], 1)
        self.assertGreaterEqual(len(multilingual["Multilingual ASR"]["models"]), 1)
        self.assertTrue(all(row.get("framework") for row in multilingual["Multilingual ASR"]["models"]))
        self.assertEqual(len(multilingual["Multilingual LLM"]["models"]), 1)
        self.assertEqual(len(multilingual["Multilingual TTS"]["models"]), 2)
        self.assertEqual([row["id"] for row in ui["listeners"]], ["koboldcpp"])
        self.assertEqual(ui["listeners"][0]["title"], "KoboldCpp")
        self.assertEqual(ui["listeners"][0]["model_state"], "none")
        self.assertEqual(coding["llm-coding-dense"]["service_id"], "llamacpp")
        self.assertEqual(coding["llm-coding-dense"]["mode"], "load_on_first")
        self.assertEqual(coding["llm-coding-dense"]["model"], "Muse-Glimmer-1.5-30B-UD-IQ3_XXS")
        self.assertEqual(coding["llm-coding-dense"]["models"][0]["id"], "Muse-Glimmer-1.5-30B-UD-IQ3_XXS")
        self.assertEqual(ui["combinations"], sorted(speech_stages.COMBINATIONS, key=str.casefold))
        self.assertEqual(
            ui["stage_modes"],
            [{"id": mode, "title": service_lifecycle.MODE_TITLES[mode]} for mode in service_lifecycle.MODES],
        )
        self.assertEqual(rows["videogen"]["view"], "videogen")
        self.assertIn("bat/windows/browser/comfyui/launch_comfyui.bat", ui["commands"]["videogen"])
        self.assertEqual(ui["gateway_links"]["sdcpp"]["href"], "/gateway/sdcpp/")
        self.assertEqual(ui["gateway_links"]["audiocpp"]["href"], "/gateway/audiocpp/")
        self.assertEqual(ui["gateway_links"]["comfyui"]["href"], "/gateway/comfyui/")
        self.assertEqual(ui["gateway_links"]["comfyui"]["label"], "comfyui")
        self.assertNotIn("strata", ui["gateway_links"])
        self.assertNotIn("services", ui["commands"])
        self.assertEqual(ui["routes"]["practice"], "/practice")
        self.assertEqual(ui["routes"]["fullstacktest"], "/fullstacktest/")
        self.assertEqual(ui["routes"]["comparison"], "/comparison/")
        self.assertEqual(ui["image_models"], sorted(ui["image_models"], key=str.casefold))
        self.assertEqual(ui["image_samplers"], sorted(ui["image_samplers"], key=str.casefold))
        self.assertEqual(
            ui["nonlocal_providers"], sorted(ui["nonlocal_providers"], key=lambda row: row["label"].casefold())
        )
        content_options = next(group["options"] for group in ui["evidence_filters"] if group["id"] == "content")
        self.assertEqual([option["label"] for option in content_options], ["Benchmarks", "Logs", "Tests"])
        links = cast(dict[str, list[dict[str, str]]], ui["links"])
        self.assertEqual([row["label"] for row in links["workbench"]], ["Kobold Lite", "Llama UI"])
        self.assertEqual(
            [row["label"] for row in links["services"]],
            sorted((row["label"] for row in links["services"]), key=str.casefold),
        )
        workbench = {row["id"]: row for row in links["workbench"]}
        services = {row["id"]: row for row in links["services"]}
        self.assertEqual(workbench["llama_ui"]["href"], "/?ui=llama")
        self.assertEqual(workbench["llama_ui"]["direct"], f"http://127.0.0.1:{base_cfg.WORKBENCH.port}/?ui=llama")
        self.assertEqual(workbench["kobold_lite"]["href"], "/gateway/koboldcpp/")
        self.assertEqual(workbench["kobold_lite"]["gateway"], "/gateway/koboldcpp/")
        self.assertEqual(workbench["kobold_lite"]["proxy"], "http://127.0.0.1:5001/")
        self.assertEqual(workbench["kobold_lite"]["direct"], "http://127.0.0.1:5002/")
        self.assertNotIn("practice", workbench)
        self.assertNotIn("fullstacktest", workbench)
        self.assertNotIn("comparison", workbench)
        self.assertNotIn("modelsettings", workbench)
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
            services["polystrata"]["proxy"], f"http://127.0.0.1:{api.SERVICE_ENDPOINTS['polystrata'].port}/"
        )
        self.assertEqual(
            services["polystrata"]["direct"], f"http://127.0.0.1:{api.SERVICE_ENDPOINTS['polystrata'].internal_port}/"
        )
        self.assertNotIn("koboldcpp", services)
        self.assertEqual(services["openwebui"]["service"], "openwebui")
        self.assertEqual(services["openwebui"]["gateway"], "/gateway/openwebui/")
        self.assertEqual(services["openwebui"]["direct"], f"http://127.0.0.1:{base_cfg.OPEN_WEBUI.port}/")
        self.assertEqual(workbench["llama_ui"]["service"], "llamacpp")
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
            rows = api.recent_runs(roots=(root,), base_dir=base)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "completed")
        self.assertEqual(rows[0]["area"], "case/unreviewed")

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
            rows = api.recent_runs(roots=(root,), base_dir=base)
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
            rows = api.recent_runs(2, roots=(root,), base_dir=base)
        self.assertEqual([row["run_id"] for row in rows], ["1795578000000000003", "1795578000000000002"])

    def test_log_tail_is_bounded_to_allowlisted_roots(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "logs"
            root.mkdir()
            path = root / "one.log"
            path.write_text("first\nsecond\nthird\n", encoding="utf-8")
            text = api.log_tail("logs/one.log", 2, roots=(root,), base_dir=base)
            rows = api.log_rows(roots=(root,), base_dir=base)
            with self.assertRaises(ValueError):
                api.log_tail("../outside.log", roots=(root,), base_dir=base)
        self.assertEqual(text, "second\nthird")
        self.assertEqual(set(rows[0]), {"path", "modified"})

    def test_status_uses_the_existing_sections(self):
        row = cast(api.ModelRow, cast(object, {"id": "a", "installed": True}))
        ram = {"total_bytes": 32 * 1024**3, "used_bytes": 8 * 1024**3, "available_bytes": 24 * 1024**3}
        seams = api.StatusSeams(services=lambda: [], models=lambda: [row], gpu=lambda: None, ram=lambda: ram)
        payload = api.status(seams=seams)
        self.assertEqual(payload["models"], {"total": 1, "installed": 1})
        self.assertEqual(payload["services"], [])
        self.assertEqual(payload["ram"], ram)
        self.assertIn("workbench", payload)


class WorkbenchActionTests(unittest.TestCase):
    def setUp(self):
        actions._owned.clear()
        actions._hosted.clear()

    def tearDown(self):
        actions._owned.clear()
        actions._hosted.clear()

    @contextmanager
    def _non_hosted_endpoint(self):
        api.LISTENER_ENDPOINTS["strata"] = api.ServiceEndpoint(8099)
        try:
            yield "strata"
        finally:
            api.LISTENER_ENDPOINTS.pop("strata", None)

    def test_workbench_actions_expose_every_listener_service(self):
        rows = actions.snapshot()
        ids = {row["id"] for row in rows}
        self.assertEqual(ids, set(api.LISTENER_ENDPOINTS))
        self.assertIn("koboldcpp", ids)
        self.assertIn("asr", ids)
        self.assertIn("sdcpp", ids)
        self.assertIn("comfyui", ids)

    def test_default_frameworks_cover_catalog_and_coding_uses_default_stack(self):
        from scripts.config.models.catalog import CATEGORIES
        from scripts.config.shared import default_stack
        from scripts.config.shared.framework_defaults import DEFAULT_FRAMEWORKS

        self.assertEqual(set(DEFAULT_FRAMEWORKS), set(CATEGORIES))
        backend = default_stack.load().backend.replace(".", "").replace(" ", "").lower()
        self.assertEqual(DEFAULT_FRAMEWORKS["llm-coding"], backend)

    def test_start_owns_the_process_it_launches(self):
        process = SimpleNamespace(pid=4321, poll=lambda: None)
        launched = []

        def launch():
            launched.append(True)
            return process

        with self._non_hosted_endpoint() as service_id:
            seams = actions.ActionSeams(
                launches=lambda **_kwargs: {service_id: ("Strata", launch)},
                port_listening=lambda _port: False,
                wait_ready=lambda *_args, **_kwargs: None,
                http_ready=lambda *_args, **_kwargs: True,
            )
            state = actions._start(service_id, seams=seams)
        self.assertTrue(state["owned"])
        self.assertEqual(state["pid"], 4321)
        self.assertEqual(len(launched), 1)

    def test_start_leaves_a_service_it_did_not_start(self):
        def launch():
            raise AssertionError("a listening service must not be launched again")

        with self._non_hosted_endpoint() as service_id:
            seams = actions.ActionSeams(
                launches=lambda **_kwargs: {service_id: ("Strata", launch)}, port_listening=lambda _port: True
            )
            with self.assertRaises(RuntimeError):
                actions._start(service_id, seams=seams)

    def test_open_webui_launch_disables_hugging_face_downloads(self):
        env = launch_all._open_webui_env(Path("data"))
        self.assertEqual(env["OFFLINE_MODE"], "true")
        self.assertEqual(env["HF_HUB_OFFLINE"], "1")
        self.assertEqual(env["EMBEDDING_MODEL_AUTO_UPDATE"], "false")
        self.assertEqual(env["RAG_EMBEDDING_MODEL_AUTO_UPDATE"], "false")

    def test_local_listeners_autostart_without_starting_frameworks(self):
        started: list[str] = []

        def start(service_id: str) -> dict[str, Any]:
            started.append(service_id)
            return {"id": service_id}

        seams = actions.ActionSeams(port_listening=lambda _port: False, start=start)
        actions.autostart_local_listeners(seams=seams)
        self.assertEqual(started, list(actions.LOCAL_LISTENERS))

    def test_local_listeners_autostart_leave_a_listening_service_alone(self):
        started: list[str] = []
        busy = api.SERVICE_ENDPOINTS["polystrata"].port

        def start(service_id: str) -> dict[str, Any]:
            started.append(service_id)
            return {"id": service_id}

        seams = actions.ActionSeams(port_listening=lambda port: port == busy, start=start)
        actions.autostart_local_listeners(seams=seams)
        expected = [service for service in actions.LOCAL_LISTENERS if service != "polystrata"]
        self.assertEqual(started, expected)

    def test_local_listener_framework_start_and_stop_leaves_listener_running(self):
        class FakeThread:
            def is_alive(self) -> bool:
                return True

        class FakeBackend:
            def __init__(self) -> None:
                self.loaded = False

            def start_backend(self) -> None:
                self.loaded = True

            def stop_backend(self) -> None:
                self.loaded = False

        backend = FakeBackend()
        listener = SimpleNamespace(thread=FakeThread(), backend=backend, stop=lambda: None)
        actions._hosted["polystrata"] = listener
        seams = actions.ActionSeams(port_listening=lambda _port: False)
        started = actions._start("polystrata", seams=seams)
        self.assertTrue(started["framework_loaded"])
        self.assertTrue(started["owned"])
        stopped = actions._stop("polystrata", seams=seams)
        self.assertFalse(stopped["framework_loaded"])
        self.assertFalse(stopped["owned"])
        self.assertIs(actions._hosted["polystrata"], listener)

    def test_local_listener_starts_and_stops_inside_workbench(self):
        stopped: list[str] = []
        started: list[tuple[str, int, int]] = []

        class FakeThread:
            def is_alive(self) -> bool:
                return True

        class FakeListener:
            thread = FakeThread()

            def stop(self) -> None:
                stopped.append("listener")

        listener = FakeListener()

        def start(service_id: str, *, public_port: int, internal_port: int, quiet: bool = False) -> FakeListener:
            started.append((service_id, public_port, internal_port))
            return listener

        launch_calls: list[str] = []
        seams = actions.ActionSeams(
            launches=lambda **_kwargs: {"polystrata": ("PolyStrata", lambda: launch_calls.append("process"))},
            port_listening=lambda _port: False,
        )
        original = actions.local_listeners.start
        actions.local_listeners.start = start
        try:
            state = actions._start("polystrata", seams=seams)
            self.assertTrue(state["owned"])
            self.assertEqual(state["pid"], os.getpid())
            self.assertIs(actions._hosted["polystrata"], listener)
            stopped_state = actions._stop("polystrata", seams=seams)
        finally:
            actions.local_listeners.start = original
        endpoint = api.SERVICE_ENDPOINTS["polystrata"]
        self.assertEqual(started, [("polystrata", endpoint.port, endpoint.internal_port)])
        self.assertEqual(launch_calls, [])
        self.assertEqual(stopped, ["listener"])
        self.assertFalse(stopped_state["owned"])
        self.assertNotIn("polystrata", actions._hosted)

    def test_hosted_asr_listener_does_not_require_stack_launcher(self):
        class FakeThread:
            def is_alive(self) -> bool:
                return True

        class FakeHandler:
            pass

        listener = SimpleNamespace(thread=FakeThread(), stop=lambda: None)
        started: list[str] = []
        runtime = SimpleNamespace(
            controls=SimpleNamespace(engine=profile_cfg.DEFAULT_ASR),
            chat_url=lambda: "http://chat.invalid",
            speech_url=lambda: "http://speech.invalid",
            persist=lambda: None,
            close=lambda: None,
        )
        sessions = SimpleNamespace(close=lambda: None)

        def start(service_id: str, **kwargs: object) -> object:
            started.append(service_id)
            return listener

        seams = actions.ActionSeams(
            launches=lambda **_kwargs: {},
            port_listening=lambda _port: False,
            saved_controls=lambda: SimpleNamespace(engine=profile_cfg.DEFAULT_ASR),
            practice_runtime=lambda *_args: runtime,
            make_handler=lambda *_args: (FakeHandler, sessions),
        )
        original = actions.local_listeners.start
        actions.local_listeners.start = start
        try:
            state = actions._start("asr", seams=seams)
        finally:
            actions.local_listeners.start = original
            actions._teardown_practice()
        self.assertTrue(state["owned"])
        self.assertEqual(state["pid"], os.getpid())
        self.assertEqual(started, ["asr"])
        self.assertIs(actions._hosted["asr"], listener)

    def test_local_listener_stop_closes_every_hosted_listener(self):
        stopped: list[str] = []

        class FakeThread:
            def is_alive(self) -> bool:
                return True

        class FakeListener:
            thread = FakeThread()

            def __init__(self, name: str) -> None:
                self.name = name

            def stop(self) -> None:
                stopped.append(self.name)

        actions._hosted["llamacpp"] = FakeListener("llamacpp")
        actions._hosted["polystrata"] = FakeListener("polystrata")
        actions.stop_local_listeners()
        self.assertEqual(sorted(stopped), ["llamacpp", "polystrata"])
        self.assertEqual(actions._hosted, {})

    def test_practice_autostart_hosts_the_workspace_in_this_process(self):
        closed: list[str] = []

        class FakeHandler:
            pass

        runtime = SimpleNamespace(
            chat_url=lambda: "http://chat.invalid",
            speech_url=lambda: "http://speech.invalid",
            persist=lambda: None,
            close=lambda: closed.append("runtime"),
        )
        sessions = SimpleNamespace(close=lambda: closed.append("sessions"))
        seams = actions.ActionSeams(
            saved_controls=lambda: SimpleNamespace(engine="engine"),
            practice_runtime=lambda *_args: runtime,
            make_handler=lambda *_args: (FakeHandler, sessions),
        )
        try:
            actions.autostart_practice(seams=seams)
            self.assertTrue(actions._practice_hosted())
            hosted = actions.practice_handler()
            assert hosted is not None
            self.assertIs(hosted[0], FakeHandler)
            actions._teardown_practice()
            self.assertFalse(actions._practice_hosted())
            self.assertEqual(closed, ["sessions", "runtime"])
        finally:
            actions._teardown_practice()

    def test_stop_refuses_a_process_it_does_not_own(self):
        with self._non_hosted_endpoint() as service_id:
            seams = actions.ActionSeams(launches=lambda **_kwargs: {service_id: ("Strata", lambda: None)})
            with self.assertRaises(RuntimeError):
                actions._stop(service_id, seams=seams)

    def test_stop_stops_only_the_owned_process(self):
        process = SimpleNamespace(pid=4321, poll=lambda: None)
        stopped: list[tuple[object, str]] = []

        def stop_owned(item: object, *, title: str) -> None:
            stopped.append((item, title))

        with self._non_hosted_endpoint() as service_id:
            actions._owned[service_id] = cast(Any, process)
            seams = actions.ActionSeams(
                launches=lambda **_kwargs: {service_id: ("Strata", lambda: None)},
                stop_owned=stop_owned,
                model_actions={},
            )
            state = actions._stop(service_id, seams=seams)
        self.assertEqual(stopped, [(process, "Strata")])
        self.assertFalse(state["owned"])
        self.assertNotIn("strata", actions._owned)

    def test_load_uses_the_owning_service_route(self):
        calls: list[tuple[str, str, dict[str, Any]]] = []

        def post(url: str, path: str, payload: dict[str, Any]) -> dict[str, Any]:
            calls.append((url, path, payload))
            return {}

        seams = actions.ActionSeams(
            launches=lambda **_kwargs: {"audiocpp": ("AudioCpp", lambda: None)},
            audio_model=lambda: {"id": "tts"},
            post=post,
        )
        actions.perform("audiocpp", "load", seams=seams)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], "/v1/models/load")
        self.assertEqual(calls[0][2], {"id": "tts"})

    def test_stage_model_actions_use_the_speech_lifecycle_not_the_framework(self):
        class FakeLifecycle:
            def __init__(self) -> None:
                self.modes = {"videogen": "unloaded"}
                self.states = {"videogen": "unloaded"}
                self.released: list[str] = []

            def release(self, stage: str) -> None:
                self.released.append(stage)
                self.states[stage] = "unloaded"

        class FakeRuntime:
            def __init__(self) -> None:
                self.lifecycle = FakeLifecycle()
                self.loaded: list[str] = []

            def load(self, stage: str) -> None:
                self.loaded.append(stage)
                self.lifecycle.states[stage] = "loaded"

            def snapshot(self) -> dict[str, Any]:
                return {"stages": {}}

        runtime = FakeRuntime()
        original = (actions._practice_runtime, actions._practice_sessions, actions._practice_handler_class)
        actions._practice_runtime = runtime
        actions._practice_sessions = SimpleNamespace(reset=lambda _engine: None)
        actions._practice_handler_class = cast(Any, object)
        seams = actions.ActionSeams(port_listening=lambda _port: False)
        try:
            actions.perform("comfyui", "load", stage="videogen", seams=seams)
            self.assertEqual(runtime.loaded, ["videogen"])
            self.assertEqual(runtime.lifecycle.modes["videogen"], "preload")
            actions.perform("comfyui", "unload", stage="videogen", seams=seams)
        finally:
            actions._practice_runtime, actions._practice_sessions, actions._practice_handler_class = original
        self.assertEqual(runtime.lifecycle.modes["videogen"], "unloaded")
        self.assertEqual(runtime.lifecycle.released, ["videogen"])

    def test_coding_model_actions_call_the_backend_model_methods(self):
        calls: list[tuple[str, str | None]] = []
        backend = SimpleNamespace(
            loaded=False,
            load_model=lambda model: calls.append(("load", model)),
            unload_model=lambda: calls.append(("unload", None)),
        )
        listener = SimpleNamespace(thread=SimpleNamespace(is_alive=lambda: True), backend=backend, stop=lambda: None)
        actions._hosted["llamacpp"] = listener
        seams = actions.ActionSeams(port_listening=lambda _port: False)
        try:
            actions.perform("llamacpp", "load", model="Muse-Glimmer", seams=seams)
            actions.perform("llamacpp", "unload", seams=seams)
        finally:
            actions._hosted.pop("llamacpp", None)
        self.assertEqual(calls, [("load", "Muse-Glimmer"), ("unload", None)])

    def test_start_many_starts_each_and_reports_failures(self):
        calls: list[str] = []

        def fake_start(service_id: str) -> dict[str, Any]:
            calls.append(service_id)
            if service_id == "b":
                raise RuntimeError("busy")
            return {"id": service_id, "owned": True}

        payload = actions.start_many(["a", "b", "a"], seams=actions.ActionSeams(start=fake_start))
        self.assertEqual(calls, ["a", "b"])
        self.assertEqual(payload["results"][0]["id"], "a")
        self.assertTrue(payload["results"][0]["state"]["owned"])
        self.assertEqual(payload["results"][1]["id"], "b")
        self.assertIn("busy", payload["results"][1]["error"])

    def test_start_many_refuses_an_empty_selection(self):
        with self.assertRaisesRegex(ValueError, "No services selected"):
            actions.start_many([])

    def test_perform_refuses_an_unknown_action(self):
        with self.assertRaises(ValueError):
            actions.perform("sdcpp", "restart")

    def test_perform_refuses_a_second_action(self):
        self.assertTrue(actions._action_lock.acquire(blocking=False))
        try:
            with self.assertRaises(BlockingIOError):
                actions.perform("sdcpp", "start")
        finally:
            actions._action_lock.release()
