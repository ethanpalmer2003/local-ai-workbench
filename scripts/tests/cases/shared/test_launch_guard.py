"""Shared launch ownership registry and batch runner contracts."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.config import launcher_base as base_cfg
from scripts.launchers import launch_util
from scripts.shared import launch_guard, launch_runner
from scripts.tests.shared import process_fixtures


class LaunchGuardTests(unittest.TestCase):
    def _registry(self) -> Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return Path(folder.name) / "launch_owners.json"

    def test_new_launch_stops_the_previous_window_or_process(self):
        for extra, own, expected in (({"host_pid": 100, "host_created": 1.0}, 101, 100), ({}, 201, 201)):
            with self.subTest(expected=expected):
                path = self._registry()
                launch_guard.record_launch("process:svc", own, created=2.0, path=path, **extra)
                state = {100: (1.0, True), 101: (2.0, True), 201: (2.0, True)}
                killed: list[int] = []

                def alive(pid: int, created: float, state=state) -> bool:
                    return state.get(pid) == (created, True)

                def kill(pid: int, state=state, killed=killed) -> None:
                    killed.append(pid)
                    for key in state:
                        state[key] = (state[key][0], False)

                result = launch_guard.replace_existing(
                    "process:svc", path=path, protected=set(), kill=kill, alive=alive, sleep=lambda _s: None
                )
                self.assertEqual(result, expected)
                self.assertEqual(killed, [expected])
                self.assertNotIn("process:svc", json.loads(path.read_text(encoding="utf-8")))

    def test_a_launch_never_stops_its_own_process_chain(self):
        path = self._registry()
        launch_guard.record_launch("process:svc", 301, created=6.0, path=path)
        killed: list[int] = []
        result = launch_guard.replace_existing(
            "process:svc",
            path=path,
            protected={301},
            kill=killed.append,
            alive=lambda _pid, _created: True,
            sleep=lambda _s: None,
        )
        self.assertIsNone(result)
        self.assertEqual(killed, [])

    def test_a_recycled_pid_is_not_treated_as_the_previous_launch(self):
        path = self._registry()
        launch_guard.record_launch("process:old", 401, created=9.0, path=path)
        killed: list[int] = []
        result = launch_guard.replace_existing(
            "process:old",
            path=path,
            protected=set(),
            kill=killed.append,
            alive=lambda _pid, _created: False,
            sleep=lambda _s: None,
        )
        self.assertIsNone(result)
        self.assertEqual(killed, [])
        self.assertNotIn("process:old", json.loads(path.read_text(encoding="utf-8")))

    def test_release_only_drops_the_matching_process(self):
        path = self._registry()
        launch_guard.record_launch("process:svc", 501, created=1.0, path=path)
        launch_guard.release_launch("process:svc", 999, path=path)
        self.assertIn("process:svc", json.loads(path.read_text(encoding="utf-8")))
        launch_guard.release_launch("process:svc", 501, path=path)
        self.assertNotIn("process:svc", json.loads(path.read_text(encoding="utf-8")))


class LaunchRunnerTests(unittest.TestCase):
    def test_splits_identity_module_and_arguments(self):
        identity, command = launch_runner._split(
            ["--identity", "AI Workbench", "--", "scripts.demo", "--flag", "value"]
        )
        self.assertEqual(
            (identity, command), ("AI Workbench", [sys.executable, "-m", "scripts.demo", "--flag", "value"])
        )

    def test_splits_an_explicit_command_with_arguments(self):
        identity, command = launch_runner._split(
            ["--identity", "ComfyUI", "--", "--exec", "python-custom", "main.py", "--port", "8188"]
        )
        self.assertEqual((identity, command), ("ComfyUI", ["python-custom", "main.py", "--port", "8188"]))

    def test_rejects_arguments_without_a_module_separator(self):
        with self.assertRaises(SystemExit):
            launch_runner._split(["--identity", "Demo", "scripts.demo"])

    def test_runs_the_module_under_its_batch_identity(self):
        calls: list[object] = []
        spawned: list[list[str]] = []
        process = mock.MagicMock()
        process.wait.return_value = 0
        with (
            mock.patch(
                "scripts.shared.launch_runner.launch_guard.replace_existing",
                side_effect=lambda key: calls.append(("replace", key)),
            ),
            mock.patch(
                "scripts.shared.launch_runner.launch_guard.record_launch",
                side_effect=lambda *args, **kwargs: calls.append(("record", args, kwargs)),
            ),
            mock.patch(
                "scripts.shared.launch_runner.launch_guard.release_launch",
                side_effect=lambda *args: calls.append(("release", args)),
            ),
            mock.patch("scripts.shared.launch_runner.platform_api.launcher_host", return_value=(700, 1.0)),
            mock.patch(
                "scripts.shared.launch_runner.subprocess.Popen",
                side_effect=lambda argv: (spawned.append(argv), process)[1],
            ),
        ):
            code = launch_runner.main(["--identity", "Demo Runner", "--", "scripts.demo", "--flag", "1"])
        self.assertEqual(code, 0)
        self.assertEqual(spawned, [[sys.executable, "-m", "scripts.demo", "--flag", "1"]])
        self.assertEqual(calls[0], ("replace", "batch:Demo Runner"))
        self.assertEqual(
            calls[1], ("record", ("batch:Demo Runner", os.getpid()), {"host_pid": 700, "host_created": 1.0})
        )
        self.assertEqual(calls[2], ("release", ("batch:Demo Runner", os.getpid())))


class LaunchUtilGuardTests(unittest.TestCase):
    def test_launch_process_replaces_previous_by_title_and_records_new_pid(self):
        calls: list[object] = []
        process = process_fixtures.fake_process(pid=4242)
        with tempfile.TemporaryDirectory() as folder:
            hooks = launch_util.LaunchHooks(
                spawn=lambda *_args, **_kwargs: process,
                prune_temp=lambda: 0,
                temp_dir=Path(folder),
                single_instance=True,
                replace_launch=lambda identity: calls.append(("replace", identity)),
                record_launch=lambda identity, pid: calls.append(("record", identity, pid)),
            )
            launch_util.launch_process(["exe"], "Demo Service", hooks=hooks)
        self.assertEqual(calls, [("replace", "process:Demo Service"), ("record", "process:Demo Service", 4242)])

    def test_launch_process_uses_the_shared_registry_by_default(self):
        calls: list[object] = []
        process = process_fixtures.fake_process(pid=4242)
        with (
            mock.patch(
                "scripts.launchers.launch_util.launch_guard.replace_existing",
                side_effect=lambda identity: calls.append(("replace", identity)),
            ),
            mock.patch(
                "scripts.launchers.launch_util.launch_guard.record_launch",
                side_effect=lambda identity, pid: calls.append(("record", identity, pid)),
            ),
            mock.patch("scripts.launchers.launch_util._prune_stale_temp", return_value=0),
            mock.patch("scripts.launchers.launch_util.platform_api.launch_options", return_value=(["exe"], {})),
            mock.patch("scripts.launchers.launch_util.subprocess.Popen", return_value=process),
        ):
            launch_util.launch_process(
                ["exe"], "Direct Service", mode=base_cfg.ConsoleTerminalLaunchMode.SPLIT_INDEPENDENT
            )
        self.assertEqual(calls, [("replace", "process:Direct Service"), ("record", "process:Direct Service", 4242)])


if __name__ == "__main__":
    unittest.main()
