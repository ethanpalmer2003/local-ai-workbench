"""The Python launcher modules own the launch settings the shell wrappers used to repeat."""

import unittest

from src.launchers.workbench import launch
from src.tools.maintenance import sync_python_env


class WorkbenchLaunchTests(unittest.TestCase):
    def test_server_arguments_add_the_lan_host_once(self):
        self.assertEqual(launch.server_arguments([]), ["--host", "0.0.0.0"])
        self.assertEqual(launch.server_arguments(["--no-browser"]), ["--host", "0.0.0.0", "--no-browser"])
        self.assertEqual(launch.server_arguments(["--host", "127.0.0.1"]), ["--host", "127.0.0.1"])

    def test_a_headless_launch_goes_through_the_launch_registry(self):
        command = launch.detached_command(["--host", "0.0.0.0"])
        self.assertIn("src.shared.launch_runner", command)
        self.assertIn("--identity", command)
        self.assertIn("AI Workbench", command)
        self.assertEqual(command[-2:], ["--host", "0.0.0.0"])


class SyncEnvironmentTests(unittest.TestCase):
    def test_the_uv_arguments_stay_locked(self):
        from src.config.shared.adoption import exclude_newer_days

        self.assertEqual(
            sync_python_env.UV_ARGS, ("sync", "--frozen", "--group", "dev", "--exclude-newer", exclude_newer_days())
        )


if __name__ == "__main__":
    unittest.main()
