"""Workbench launch takeover behavior without touching real processes."""

import unittest

from scripts.launchers.workbench import lifecycle


class FakeProcess:
    def __init__(self, pid: int, cmdline: list[str], parent: "FakeProcess | None" = None):
        self.pid = pid
        self._cmdline = cmdline
        self._parent = parent

    def cmdline(self) -> list[str]:
        return self._cmdline

    def parent(self) -> "FakeProcess | None":
        return self._parent


class WorkbenchLifecycleTests(unittest.TestCase):
    def test_replaces_an_old_workbench_and_its_launcher_window(self):
        launcher = FakeProcess(100, ["cmd.exe", "/c", "call", "C:/AI/bat/windows/browser/launch_workbench.bat"])
        server = FakeProcess(101, ["python.exe", "-m", "scripts.launchers.workbench"], parent=launcher)
        processes = {100: launcher, 101: server}
        killed: list[int] = []
        listening = {"value": True}

        def kill(pid: int) -> None:
            killed.append(pid)
            listening["value"] = False

        replaced = lifecycle.replace_existing(
            5099,
            listener_pids=lambda _port: [101],
            process_factory=processes.__getitem__,
            kill=kill,
            listening=lambda _port: listening["value"],
        )
        self.assertTrue(replaced)
        self.assertEqual(killed, [100])

    def test_stops_a_workbench_without_a_matching_launcher_parent(self):
        server = FakeProcess(101, ["python.exe", "-m", "scripts.launchers.workbench"])
        killed: list[int] = []
        replaced = lifecycle.replace_existing(
            5099,
            listener_pids=lambda _port: [101],
            process_factory={101: server}.__getitem__,
            kill=killed.append,
            listening=lambda _port: False,
        )
        self.assertTrue(replaced)
        self.assertEqual(killed, [101])

    def test_refuses_to_replace_an_unrelated_service(self):
        other = FakeProcess(200, ["python.exe", "-m", "scripts.launchers.sdcpp.proxy"])
        with self.assertRaisesRegex(RuntimeError, "held by"):
            lifecycle.replace_existing(
                5099,
                listener_pids=lambda _port: [200],
                process_factory={200: other}.__getitem__,
                kill=lambda _pid: None,
                listening=lambda _port: True,
            )

    def test_prunes_stale_launcher_windows_but_keeps_current_chain(self):
        current = FakeProcess(10, ["cmd.exe", "/c", "launch_workbench.bat"])
        stale = FakeProcess(11, ["cmd.exe", "/c", "launch_workbench.bat"])
        other = FakeProcess(12, ["python.exe", "something_else.py"])
        killed: list[int] = []
        removed = lifecycle.prune_stale_launchers(processes=[current, stale, other], protected={10}, kill=killed.append)
        self.assertEqual(removed, [11])
        self.assertEqual(killed, [11])

    def test_reports_no_running_workbench(self):
        self.assertFalse(lifecycle.replace_existing(5099, listener_pids=lambda _port: []))


if __name__ == "__main__":
    unittest.main()
