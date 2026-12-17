"""Windows taskkill and owned port process behavior without real kills."""

import contextlib
import io
import unittest
from types import SimpleNamespace

from scripts.shared import processes
from scripts.shared.platform.windows import processes as windows_processes


class WindowsProcessOwnershipTests(unittest.TestCase):
    def test_owned_port_kill_stops_only_owned_pids(self):
        killed: list[int] = []
        processes.kill_owned_processes_on_ports(
            [9931], owned_pids={4242}, listening=lambda _port: [4242], kill=lambda pid, **_kwargs: killed.append(pid)
        )
        self.assertEqual(killed, [4242])
        commands: list[list[str]] = []

        def run(command: list[str], **_kwargs: object):
            commands.append(command)
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        windows_processes.kill_process_tree(4242, set(), lambda: None, lambda _pid: False, run=run)
        self.assertEqual(commands[0][:4], ["taskkill", "/F", "/T", "/PID"])

    def test_taskkill_reports_no_running_instance_as_benign(self):
        result = SimpleNamespace(
            returncode=128,
            stdout="",
            stderr="ERROR: The process 16696 could not be terminated.\nReason: There is no running instance of the task.",
        )
        with contextlib.redirect_stdout(io.StringIO()) as output:
            windows_processes.kill_process_tree(
                16696, set(), lambda: None, lambda _pid: False, run=lambda *_args, **_kwargs: result
            )
        self.assertNotIn("WARN", output.getvalue())


if __name__ == "__main__":
    unittest.main()
