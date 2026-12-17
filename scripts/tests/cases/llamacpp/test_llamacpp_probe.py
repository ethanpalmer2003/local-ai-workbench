"""A llama.cpp probe starts through the launcher, reports one request, and stops its own server."""

import inspect
import io
import subprocess
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from scripts.config import launcher_base as base_cfg
from scripts.launchers import launch_util
from scripts.launchers.llamacpp import llamacpp
from scripts.launchers.llamacpp.llamacpp import LlamaConfig
from scripts.shared import wait


class _Response:
    status_code = 200

    def json(self) -> dict[str, object]:
        return {
            "choices": [{"message": {"content": "A calm sea."}}],
            "usage": {"completion_tokens": 4},
            "timings": {"predicted_per_second": 42.0, "draft_n": 6, "draft_n_accepted": 4},
        }


class LlamaProbeTests(unittest.TestCase):
    def _conf(self) -> LlamaConfig:
        return LlamaConfig("qwen4", port=18511)

    def test_a_successful_probe_reports_the_reply_and_stops_the_server(self):
        conf = self._conf()
        killed: list[tuple[int, int | None]] = []

        def kill(pid: int, *, ports: int | None = None) -> None:
            killed.append((pid, ports))

        with redirect_stdout(io.StringIO()) as output:
            code = llamacpp._probe(
                conf,
                launcher=lambda **_kwargs: SimpleNamespace(pid=11),
                killer=kill,
                snapshotter=lambda _pid: None,
                requester=lambda *_args, **_kwargs: _Response(),
            )
        self.assertEqual(code, 0)
        self.assertIn("[OK] qwen4: 4 tokens, 42.0 tok/s", output.getvalue())
        self.assertIn("draft 6 tokens, 4 accepted", output.getvalue())
        self.assertEqual(killed, [(11, conf.port)])

    def test_probe_main_forwards_a_build_and_ini_overrides(self):
        captured: list[LlamaConfig] = []

        def runner(conf: LlamaConfig) -> int:
            captured.append(conf)
            return 0

        self.assertEqual(
            llamacpp._probe_main(
                [
                    "--probe",
                    "--ini-profile",
                    "qwen4",
                    "--llama-cpp-build",
                    "rocm-lemonade",
                    "--ini-set",
                    "ctx-size=131072",
                ],
                runner=runner,
            ),
            0,
        )
        conf = captured[0]
        self.assertEqual(conf.build_dir, Path(base_cfg.LLAMACPP_BUILDS["rocm-lemonade"].bin_dir))
        self.assertEqual(conf.ini_overrides["ctx-size"], "131072")

    def test_a_server_that_does_not_start_is_one_failure_line(self):
        def failing(**_kwargs: object) -> object:
            raise TimeoutError("no ready")

        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(llamacpp._probe(self._conf(), launcher=failing), 1)
        self.assertIn("[FAIL] qwen4 did not start", output.getvalue())

    def test_an_exited_server_names_its_code_not_a_timeout(self):
        def failing(**_kwargs: object) -> object:
            raise RuntimeError("llama-server exited with code 1")

        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(llamacpp._probe(self._conf(), launcher=failing), 1)
        self.assertIn("exited with code 1", output.getvalue())


class ReadinessTests(unittest.TestCase):
    def test_the_wait_helpers_require_an_explicit_process(self):
        for function in (wait.wait_ready, launch_util.wait_for_backend):
            with self.subTest(function=function.__name__):
                parameter = inspect.signature(function).parameters["process"]
                self.assertIs(parameter.default, inspect.Parameter.empty)

    def test_a_dead_process_ends_the_wait_at_once(self):
        process = cast("subprocess.Popen[Any]", cast(object, SimpleNamespace(poll=lambda: 1, returncode=1)))
        started = time.monotonic()
        self.assertFalse(
            launch_util.wait_for_backend(18599, 30, interval_s=0.2, process=process, running=lambda _port: False)
        )
        self.assertLess(time.monotonic() - started, 2)

    def test_the_monitor_hands_the_process_to_the_wait(self):
        waited: dict[str, object] = {}

        def waiter(port: int, _timeout: float, *, process: object) -> bool:
            waited.update(port=port, process=process)
            return True

        monitor = llamacpp.LlamaMonitor(Path("probe.log"), waiter=waiter)
        process = cast("subprocess.Popen[Any]", cast(object, SimpleNamespace(poll=lambda: None, returncode=None)))
        with redirect_stdout(io.StringIO()):
            self.assertTrue(monitor.wait_ready(18599, process))
        self.assertIsNotNone(waited["process"])
        self.assertEqual(waited["port"], 18599)


if __name__ == "__main__":
    unittest.main()
