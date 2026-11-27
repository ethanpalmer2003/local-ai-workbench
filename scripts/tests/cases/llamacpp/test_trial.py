"""The shared trial server: one lifetime for every benchmark runner."""

import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scripts.benchmarks.llamacpp import trial
from scripts.tests.shared.process_fixtures import running_process


def _config() -> Mock:
    config = Mock(port=9931, build_dir=Path("."), build_env={})
    config.build_cmd.return_value = ["llama-server", "--alias", "active"]
    return config


class RunningServerTests(unittest.TestCase):
    def _launched(self, wait: bool):
        process = running_process(pid=123)
        for patcher in (
            patch.object(trial.launch_util, "llama_server_running", return_value=False),
            patch.object(trial.launch_util, "port_listening", return_value=False),
            patch.object(trial.launch_util, "launch_process", return_value=process),
            patch.object(trial.gpu_selection, "resolve_env", side_effect=lambda env: env),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        ready = patch.object(trial, "await_http").start()
        stop = patch.object(trial, "stop_server").start()
        self.addCleanup(patch.stopall)
        with trial.running_server(_config(), Path("log.txt"), title="test", wait=wait) as server:
            self.assertEqual(server.base_url, "http://127.0.0.1:9931")
            self.assertEqual(server.command, ["llama-server", "--alias", "active"])
        return ready, stop, process

    def test_a_ready_server_waits_before_the_caller_sees_it(self):
        ready, stop, process = self._launched(wait=True)
        ready.assert_called_once()
        stop.assert_called_once_with(process)

    def test_an_unready_handover_skips_the_wait_and_still_stops(self):
        ready, stop, process = self._launched(wait=False)
        ready.assert_not_called()
        stop.assert_called_once_with(process)

    def test_an_alias_rewrite_replaces_the_configured_name(self):
        with (
            patch.object(trial.launch_util, "llama_server_running", return_value=False),
            patch.object(trial.launch_util, "port_listening", return_value=False),
            patch.object(trial.launch_util, "launch_process", return_value=running_process(pid=1)) as launched,
            patch.object(trial.gpu_selection, "resolve_env", side_effect=lambda env: env),
            patch.object(trial, "await_http"),
            patch.object(trial, "stop_server"),
            trial.running_server(_config(), Path("log.txt"), title="test", alias="other"),
        ):
            pass
        self.assertEqual(launched.call_args.args[0][-1], "other")


if __name__ == "__main__":
    unittest.main()
