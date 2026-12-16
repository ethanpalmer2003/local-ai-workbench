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
from unittest.mock import patch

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
        with (
            patch.object(llamacpp, "launch", return_value=SimpleNamespace(pid=11)),
            patch.object(llamacpp, "kill_process_tree") as killed,
            patch.object(llamacpp, "get_gpu_memory_snapshot", return_value=None),
            patch.object(llamacpp.requests, "post", return_value=_Response()),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(llamacpp.probe(conf), 0)
        self.assertIn("[OK] qwen4: 4 tokens, 42.0 tok/s", output.getvalue())
        self.assertIn("draft 6 tokens, 4 accepted", output.getvalue())
        killed.assert_called_once_with(11, ports=conf.port)

    def test_probe_main_forwards_a_build_and_ini_overrides(self):
        with patch.object(llamacpp, "probe", return_value=0) as run:
            llamacpp.probe_main(
                [
                    "--probe",
                    "--ini-profile",
                    "qwen4",
                    "--llama-cpp-build",
                    "rocm-lemonade",
                    "--ini-set",
                    "ctx-size=131072",
                ]
            )
        conf = run.call_args.args[0]
        self.assertEqual(conf.build_dir, Path(base_cfg.LLAMACPP_BUILDS["rocm-lemonade"].bin_dir))
        self.assertEqual(conf.ini_overrides["ctx-size"], "131072")

    def test_a_server_that_does_not_start_is_one_failure_line(self):
        with (
            patch.object(llamacpp, "launch", side_effect=TimeoutError("no ready")),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(llamacpp.probe(self._conf()), 1)
        self.assertIn("[FAIL] qwen4 did not start", output.getvalue())

    def test_an_exited_server_names_its_code_not_a_timeout(self):
        with (
            patch.object(llamacpp, "launch", side_effect=RuntimeError("llama-server exited with code 1")),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(llamacpp.probe(self._conf()), 1)
        self.assertIn("exited with code 1", output.getvalue())


class ReadinessTests(unittest.TestCase):
    def test_the_wait_helpers_require_an_explicit_process(self):
        for function in (wait.wait_ready, launch_util.wait_for_backend):
            with self.subTest(function=function.__name__):
                parameter = inspect.signature(function).parameters["process"]
                self.assertIs(parameter.default, inspect.Parameter.empty)

    def test_a_dead_process_ends_the_wait_at_once(self):
        process = cast("subprocess.Popen[Any]", cast(object, SimpleNamespace(poll=lambda: 1, returncode=1)))
        with patch.object(launch_util, "backend_running", return_value=False):
            started = time.monotonic()
            self.assertFalse(launch_util.wait_for_backend(18599, 30, interval_s=0.2, process=process))
            self.assertLess(time.monotonic() - started, 2)

    def test_the_monitor_hands_the_process_to_the_wait(self):
        monitor = llamacpp.LlamaMonitor(Path("probe.log"))
        process = cast("subprocess.Popen[Any]", cast(object, SimpleNamespace(poll=lambda: None, returncode=None)))
        with patch.object(llamacpp, "wait_for_backend", return_value=True) as waited, redirect_stdout(io.StringIO()):
            self.assertTrue(monitor.wait_ready(18599, process))
        self.assertIsNotNone(waited.call_args.kwargs["process"])


if __name__ == "__main__":
    unittest.main()
