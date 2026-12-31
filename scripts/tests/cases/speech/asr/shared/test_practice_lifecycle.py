"""Eviction priority and VRAM measurement contracts without models or GPU access."""

import unittest
from types import SimpleNamespace

from scripts.config import launcher_profiles as profile_cfg
from scripts.tests.shared.process_fixtures import running_process


class PracticeLifecycleTests(unittest.TestCase):
    def test_evict_mode_pre_evicts_only_the_lowest_priority_stage_needed_for_known_vram(self):
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        usage = {"used": 0.0, "total": 12000.0}
        sizes = {"tts": 2000.0, "image": 3000.0, "llm": 4000.0, "asr": 5000.0}
        processes = {
            stage: running_process(pid=pid) for stage, pid in {"tts": 401, "image": 402, "llm": 403, "asr": 404}.items()
        }
        by_pid = {str(process.pid): stage for stage, process in processes.items()}

        def start(stage):
            def launch():
                usage["used"] += sizes[stage]
                return processes[stage]

            return launch

        def stop(process):
            usage["used"] -= sizes[by_pid[str(process.pid)]]

        services = {stage: Service(start(stage)) for stage in sizes}
        manager = ServiceLifecycle(
            services,
            {stage: stage for stage in services},
            vram=lambda: (usage["used"], usage["total"]),
            estimates={"asr": 5000.0},
            stop=stop,
        )
        for stage in ("tts", "image", "llm"):
            manager.ensure(stage)
        for stage in services:
            manager.modes[stage] = "evictable"
        manager.ensure("asr")
        self.assertNotIn("tts", services["tts"].residents)
        self.assertIn("image", services["image"].residents)
        self.assertIn("llm", services["llm"].residents)
        self.assertIn("asr", services["asr"].residents)
        self.assertEqual([row for row in manager.events if row.get("reason") == "evicted"][0]["stage"], "tts")
        snapshot = manager.snapshot()["stages"]
        self.assertEqual(snapshot["asr"]["required_mb"], 5000.0)
        self.assertEqual(snapshot["asr"]["requirement_source"], "measured")
        manager.close()

    def test_evict_mode_retries_after_failure_skipping_active_and_non_evictable_stages(self):
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        processes = {
            stage: running_process(pid=pid) for stage, pid in {"tts": 501, "asr": 502, "image": 503, "llm": 504}.items()
        }
        asr_calls = 0

        def start_asr():
            nonlocal asr_calls
            asr_calls += 1
            if asr_calls == 1:
                raise RuntimeError("out of memory")
            return processes["asr"]

        def start_of(stage: str):
            return lambda: processes[stage]

        services = {
            "tts": Service(start_of("tts")),
            "asr": Service(start_asr),
            "image": Service(start_of("image")),
            "llm": Service(start_of("llm")),
        }
        stopped: list[object] = []
        manager = ServiceLifecycle(services, {stage: stage for stage in services}, stop=stopped.append)
        for stage in services:
            manager.modes[stage] = "evictable"
        manager.ensure("tts")
        manager.ensure("image")
        manager.ensure("llm")
        with manager.use("image"):
            manager.ensure("asr")
        self.assertEqual(asr_calls, 2)
        self.assertEqual(stopped, [processes["tts"]])
        self.assertNotIn("tts", services["tts"].residents)
        self.assertIn("image", services["image"].residents)
        self.assertIn("llm", services["llm"].residents)
        self.assertIn("asr", services["asr"].residents)
        self.assertEqual(manager.events[-1]["phase"], "request")
        manager.close()

    def test_heavy_stage_reports_error_instead_of_evicting_lighter_residents(self):
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        usage = {"used": 10000.0, "total": 15000.0}
        processes = {stage: running_process(pid=pid) for stage, pid in {"tts": 701, "llm": 702, "video": 703}.items()}
        services = {
            "tts": Service(lambda: processes["tts"]),
            "llm": Service(lambda: processes["llm"]),
            "videogen": Service(lambda: processes["video"]),
        }
        manager = ServiceLifecycle(
            services,
            {stage: stage for stage in services},
            vram=lambda: (usage["used"], usage["total"]),
            estimates={"videogen": 6000.0},
            stop=lambda _process: None,
        )
        manager.ensure("tts")
        manager.modes["tts"] = "evictable"
        with self.assertRaisesRegex(RuntimeError, "needs 6000 MB VRAM"):
            manager.ensure("videogen")
        self.assertIn("tts", services["tts"].residents)
        self.assertNotIn("videogen", services["videogen"].residents)
        manager.close()

    def test_evict_mode_does_not_evict_non_evictable_residents(self):
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        tts_process = running_process(pid=601)

        def start_llm():
            raise RuntimeError("out of memory")

        tts = Service(lambda: tts_process)
        llm = Service(start_llm)
        manager = ServiceLifecycle({"tts": tts, "llm": llm}, {"tts": "tts", "llm": "llm"}, stop=lambda _process: None)
        manager.ensure("tts")
        with self.assertRaisesRegex(RuntimeError, "out of memory"):
            manager.ensure("llm")
        self.assertIn("tts", tts.residents)
        self.assertEqual(manager.states["llm"], "failed")
        manager.close()

    def test_reset_default_selects_plain_workbench_picks(self):
        from scripts.launchers.speech.asr.shared import stages as speech_stages

        selected, reset_calls = [], []

        def select(picks, before):
            before()
            selected.append(picks)

        modes = {"asr": "unloaded", "tts": "evictable", "llm": "preload", "image": "unloaded", "videogen": "evictable"}
        released: list[str] = []
        runtime = SimpleNamespace(
            select=select,
            controls=SimpleNamespace(engine="engine", catalog=lambda: {"selected": "default"}),
            lifecycle=SimpleNamespace(modes=modes, release=released.append),
        )
        sessions = SimpleNamespace(reset=lambda engine: reset_calls.append(engine))
        self.assertEqual(speech_stages.reset_default(runtime, sessions), {"selected": "default"})
        self.assertEqual(
            selected,
            [{"asr": profile_cfg.DEFAULT_ASR.value, "tts": profile_cfg.DEFAULT_TTS, "llm": profile_cfg.DEFAULT_LLM}],
        )
        self.assertEqual(reset_calls, ["engine"])
        self.assertEqual(set(modes.values()), {"load_on_first"})
        self.assertEqual(released, list(speech_stages.STAGES))

    def test_select_combination_only_selects_picks_without_loading(self):
        from scripts.launchers.speech.asr.shared import stages as speech_stages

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
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle
        from scripts.launchers.speech.asr.shared import stages as speech_stages

        manager = ServiceLifecycle({"chat": Service(lambda: None)}, {"llm": "chat"})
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
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle
        from scripts.launchers.speech.asr.shared import stages as speech_stages

        names = ("asr", "tts", "llm", "image", "videogen")
        manager = ServiceLifecycle({name: Service(lambda: None) for name in names}, {name: name for name in names})
        runtime = SimpleNamespace(lifecycle=manager, snapshot=manager.snapshot)
        order = ["llm", "tts", "asr", "image", "videogen"]
        snapshot = speech_stages.change_priority_order(runtime, order)
        self.assertEqual(
            {stage: info["priority"] for stage, info in snapshot["stages"].items()},
            {stage: index for index, stage in enumerate(order, start=1)},
        )
        for invalid in (["llm"], ["llm", "llm", "asr", "image", "videogen"], ["llm", "tts"], "llm"):
            with self.assertRaisesRegex(ValueError, "Order"):
                speech_stages.change_priority_order(runtime, invalid)
        manager.close()


if __name__ == "__main__":
    unittest.main()
