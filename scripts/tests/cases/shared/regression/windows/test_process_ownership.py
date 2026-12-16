"""Windows taskkill and owned port process behavior without real kills."""

import contextlib
import io
import unittest
from unittest.mock import Mock, patch

from scripts.shared import processes
from scripts.shared.platform.windows import processes as windows_processes


class WindowsProcessOwnershipTests(unittest.TestCase):
    def test_owned_port_kill_stops_only_owned_pids(self):
        with (
            patch.object(processes, "listening_process_ids", return_value=[4242]),
            patch.object(processes, "_pid_alive", return_value=False),
            patch.object(windows_processes.subprocess, "run") as run,
        ):
            processes.kill_owned_processes_on_ports([9931], owned_pids={4242})
        self.assertEqual(run.call_args.args[0][:4], ["taskkill", "/F", "/T", "/PID"])

    def test_taskkill_reports_no_running_instance_as_benign(self):
        result = Mock(
            returncode=128,
            stdout="",
            stderr="ERROR: The process 16696 could not be terminated.\nReason: There is no running instance of the task.",
        )
        with (
            patch.object(processes, "_pid_alive", return_value=False),
            patch.object(windows_processes.subprocess, "run", return_value=result),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            processes.kill_process_tree(16696)
        self.assertNotIn("WARN", output.getvalue())


if __name__ == "__main__":
    unittest.main()
