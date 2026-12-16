"""Eviction priority and VRAM measurement contracts without models or GPU access."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from scripts.config import launcher_profiles as profile_cfg
from scripts.tests.shared.process_fixtures import running_process


class PracticeLifecycleTests(unittest.TestCase):
    def test_evict_mode_pre_evicts_only_the_lowest_priority_stage_needed_for_known_vram(self):
        from scripts.launchers.shared.services import service_lifecycle as owner
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        usage = {"used": 10000.0, "total": 16000.0}
        processes = {stage: running_process(pid=pid) for stage, pid in {"tts": 401, "asr": 402, "llm": 403}.items()}

        def start(stage):
            def launch():
                usage["used"] += {"tts": 0.0, "asr": 1000.0, "llm": 6000.0}[stage]
                return processes[stage]

            return launch

        def stop(process):
            usage["used"] -= {"401": 0.0, "402": 1000.0, "403": 6000.0}[str(process.pid)]

        services = {stage: Service(start(stage)) for stage in ("tts", "asr", "llm")}
        measured = Mock()
        manager = ServiceLifecycle(
            services,
            {stage: stage for stage in services},
            models={"llm": "model.gguf"},
            vram=lambda: (usage["used"], usage["total"]),
            estimates={"llm": 6000.0},
            on_measured=measured,
        )
        with patch.object(owner, "stop_owned", side_effect=stop):
            manager.ensure("tts")
            manager.ensure("asr")
            manager.modes["tts"] = manager.modes["asr"] = "evictable"
            manager.modes["llm"] = "evictable"
            manager.ensure("llm")
            self.assertIn("tts", services["tts"].residents)
            self.assertNotIn("asr", services["asr"].residents)
            self.assertIn("llm", services["llm"].residents)
            self.assertEqual([row for row in manager.events if row.get("reason") == "evicted"][0]["stage"], "asr")
            snapshot = manager.snapshot()["stages"]
            self.assertEqual(snapshot["llm"]["required_mb"], 6000.0)
            self.assertEqual(snapshot["llm"]["requirement_source"], "measured")
            measured.assert_any_call("llm", 6000.0)
            manager.close()

    def test_evict_mode_retries_after_failure_skipping_active_and_non_evictable_stages(self):
        from scripts.launchers.shared.services import service_lifecycle as owner
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        processes = {
            stage: running_process(pid=pid) for stage, pid in {"tts": 501, "asr": 502, "image": 503, "llm": 504}.items()
        }
        llm_start = Mock(side_effect=[RuntimeError("out of memory"), processes["llm"]])
        services = {
            "tts": Service(Mock(return_value=processes["tts"])),
            "asr": Service(Mock(return_value=processes["asr"])),
            "image": Service(Mock(return_value=processes["image"])),
            "llm": Service(llm_start),
        }
        manager = ServiceLifecycle(services, {stage: stage for stage in services})
        with patch.object(owner, "stop_owned") as stop:
            for stage in services:
                manager.modes[stage] = "evictable"
            manager.ensure("tts")
            manager.ensure("asr")
            manager.ensure("image")
            with manager.use("image"):
                manager.ensure("llm")
            self.assertEqual(llm_start.call_count, 2)
            stop.assert_called_once_with(processes["asr"])
            self.assertIn("tts", services["tts"].residents)
            self.assertNotIn("asr", services["asr"].residents)
            self.assertIn("image", services["image"].residents)
            self.assertIn("llm", services["llm"].residents)
            self.assertEqual(manager.events[-1]["phase"], "request")
            manager.close()

    def test_evict_mode_does_not_evict_non_evictable_residents(self):
        from scripts.launchers.shared.services import service_lifecycle as owner
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        tts_process = running_process(pid=601)
        tts = Service(Mock(return_value=tts_process))
        llm = Service(Mock(side_effect=RuntimeError("out of memory")))
        manager = ServiceLifecycle({"tts": tts, "llm": llm}, {"tts": "tts", "llm": "llm"})
        with patch.object(owner, "stop_owned"):
            manager.ensure("tts")
            with self.assertRaisesRegex(RuntimeError, "out of memory"):
                manager.ensure("llm")
            self.assertIn("tts", tts.residents)
            self.assertEqual(manager.states["llm"], "failed")
            manager.close()

    def test_reset_default_selects_plain_workbench_picks(self):
        from scripts.launchers.asr.shared import stages as speech_stages

        selected, reset_calls = [], []

        def select(picks, before):
            before()
            selected.append(picks)

        runtime = SimpleNamespace(
            select=select, controls=SimpleNamespace(engine="engine", catalog=lambda: {"selected": "default"})
        )
        sessions = SimpleNamespace(reset=lambda engine: reset_calls.append(engine))
        self.assertEqual(speech_stages.reset_default(runtime, sessions), {"selected": "default"})
        self.assertEqual(
            selected,
            [{"asr": profile_cfg.DEFAULT_ASR.value, "tts": profile_cfg.DEFAULT_TTS, "llm": profile_cfg.DEFAULT_LLM}],
        )
        self.assertEqual(reset_calls, ["engine"])

    def test_select_combination_only_selects_picks_without_loading(self):
        from scripts.launchers.asr.shared import stages as speech_stages

        selected, reset_calls = [], []

        def select(picks, before):
            before()
            selected.append(picks)

        runtime = SimpleNamespace(
            select=select, snapshot=lambda: {"stages": {}}, controls=SimpleNamespace(engine="engine")
        )
        sessions = SimpleNamespace(reset=lambda engine: reset_calls.append(engine))
        self.assertEqual(speech_stages.select_combination(runtime, "language_llm_tts_asr", sessions), {"stages": {}})
        self.assertEqual(
            selected,
            [
                {
                    "asr": profile_cfg.DEFAULT_ASR.value,
                    "tts": profile_cfg.DEFAULT_MULTILINGUAL_TTS,
                    "llm": profile_cfg.DEFAULT_MULTILINGUAL_LLM,
                }
            ],
        )
        self.assertEqual(reset_calls, ["engine"])

    def test_stage_priority_is_validated_and_stored(self):
        from scripts.launchers.asr.shared import stages as speech_stages
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        manager = ServiceLifecycle({"chat": Service(Mock())}, {"llm": "chat"})
        runtime = SimpleNamespace(lifecycle=manager, snapshot=manager.snapshot)
        snapshot = speech_stages.change_priority(runtime, {"stage": "llm", "priority": 2})
        self.assertEqual(snapshot["stages"]["llm"]["priority"], 2)
        self.assertEqual(manager.priorities["llm"], 2)
        for value in (0, 6, True, "2"):
            with self.assertRaisesRegex(ValueError, "Priority"):
                speech_stages.change_priority(runtime, {"stage": "llm", "priority": value})
        with self.assertRaisesRegex(ValueError, "stage"):
            speech_stages.change_priority(runtime, {"stage": "image", "priority": 2})
        manager.close()

    def test_eviction_order_assigns_unique_ranks_from_evicted_first(self):
        from scripts.launchers.asr.shared import stages as speech_stages
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        names = ("asr", "tts", "llm", "image", "video")
        manager = ServiceLifecycle({name: Service(Mock()) for name in names}, {name: name for name in names})
        runtime = SimpleNamespace(lifecycle=manager, snapshot=manager.snapshot)
        order = ["llm", "tts", "asr", "image", "video"]
        snapshot = speech_stages.change_priority_order(runtime, order)
        self.assertEqual(
            {stage: info["priority"] for stage, info in snapshot["stages"].items()},
            {stage: index for index, stage in enumerate(order, start=1)},
        )
        for invalid in (["llm"], ["llm", "llm", "asr", "image", "video"], ["llm", "tts"], "llm"):
            with self.assertRaisesRegex(ValueError, "Order"):
                speech_stages.change_priority_order(runtime, invalid)
        manager.close()


if __name__ == "__main__":
    unittest.main()
