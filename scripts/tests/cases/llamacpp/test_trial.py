"""The shared trial server: one lifetime for every benchmark runner."""

import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from scripts.benchmarks.llamacpp import trial
from scripts.config.llamacpp.profiles import QWEN4_DEFAULTS
from scripts.launchers.llamacpp.llamacpp import LlamaConfig
from scripts.tests.shared.process_fixtures import running_process


def _config() -> LlamaConfig:
    return cast(
        LlamaConfig,
        cast(
            object,
            SimpleNamespace(
                port=9931,
                build_dir=Path("."),
                build_env={},
                build_cmd=lambda _log: ["llama-server", "--alias", "active"],
            ),
        ),
    )


class TrialConfigTests(unittest.TestCase):
    def test_speculation_keeps_the_configured_build_port_and_ini(self):
        conf = SimpleNamespace(
            profile=QWEN4_DEFAULTS,
            ini_overrides={"existing": "value"},
            build_env={"HIP_VISIBLE_DEVICES": "0"},
            build_dir=Path("build"),
            port=9999,
        )
        trial_config = trial.speculation_config(cast(LlamaConfig, cast(object, conf)), {"spec-draft-n-max": "4"})
        self.assertIsNot(trial_config, conf)
        self.assertEqual(trial_config.build_env, {"HIP_VISIBLE_DEVICES": "0"})
        self.assertEqual(trial_config.build_dir, Path("build"))
        self.assertEqual(trial_config.port, 9999)
        self.assertEqual(trial_config.ini_overrides["existing"], "value")
        self.assertEqual(trial_config.ini_overrides["spec-draft-n-max"], "4")
        self.assertEqual(trial_config.profile.extra_args["spec-draft-n-max"], "4")

    def test_native_guard_runs_before_a_trial_process_is_launched(self):
        launches: list[tuple[object, ...]] = []

        def fail(_label: str) -> None:
            raise RuntimeError("sandbox")

        def launch(*args: object, **_kwargs: object) -> Any:
            launches.append(args)
            return None

        seams = trial.RunSeams(require_native=fail, launch=launch)
        with (
            self.assertRaisesRegex(RuntimeError, "sandbox"),
            trial.running_server(_config(), Path("unused.log"), title="test", seams=seams),
        ):
            pass
        self.assertEqual(launches, [])


class RunningServerTests(unittest.TestCase):
    def _launched(self, wait: bool):
        process = running_process(pid=123)
        ready: list[tuple[object, ...]] = []
        stopped: list[Any] = []

        def mark_ready(base: str, target: object, timeout: float) -> None:
            ready.append((base, target, timeout))

        def stop(target: Any) -> None:
            stopped.append(target)

        seams = trial.RunSeams(
            require_native=lambda _label: None,
            llama_running=lambda: False,
            port_open=lambda _port: False,
            launch=lambda *_args, **_kwargs: process,
            wait=mark_ready,
            stop=stop,
        )
        with trial.running_server(_config(), Path("log.txt"), title="test", wait=wait, seams=seams) as server:
            self.assertEqual(server.base_url, "http://127.0.0.1:9931")
            self.assertEqual(server.command, ["llama-server", "--alias", "active"])
        return ready, stopped, process

    def test_a_ready_server_waits_before_the_caller_sees_it(self):
        ready, stopped, process = self._launched(wait=True)
        self.assertEqual(len(ready), 1)
        self.assertEqual(stopped, [process])

    def test_an_unready_handover_skips_the_wait_and_still_stops(self):
        ready, stopped, process = self._launched(wait=False)
        self.assertEqual(ready, [])
        self.assertEqual(stopped, [process])

    def test_an_alias_rewrite_replaces_the_configured_name(self):
        launched: list[list[str]] = []

        def launch(_conf: object, command: list[str], _log: Path, **_kwargs: object) -> Any:
            launched.append(list(command))
            return running_process(pid=1)

        seams = trial.RunSeams(
            require_native=lambda _label: None,
            llama_running=lambda: False,
            port_open=lambda _port: False,
            launch=launch,
            wait=lambda *_args, **_kwargs: None,
            stop=lambda _process: None,
        )
        with trial.running_server(_config(), Path("log.txt"), title="test", alias="other", seams=seams):
            pass
        self.assertEqual(launched[0][-1], "other")


if __name__ == "__main__":
    unittest.main()
