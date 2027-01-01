"""Windows console launch options, process ownership, job objects and GPU counter parsing."""

import unittest

from scripts.config import project_config as project_cfg
from scripts.launchers import launch_util
from scripts.launchers.runtime.windows import gpu_memory as windows_gpu_memory
from scripts.shared.platform import api as platform_api
from scripts.shared.platform.windows import launch as windows_launch
from scripts.shared.platform.windows import processes as windows_processes


class FakePsutilProcess:
    def __init__(self, info):
        self.info = info

    def as_dict(self, attrs=None, ad_value=None):
        return self.info


class FakeKernel:
    def __init__(self, *, job=456, assign=True, set_information=True):
        self.job = job
        self.assign = assign
        self.set_information = set_information
        self.open_handles: list[int] = []
        self.assigned: list[tuple[object, object]] = []
        self.closed: list[object] = []

    def OpenProcess(self, *args):
        self.open_handles.append(123)
        return 123 if self.open_handles else 0

    def CreateJobObjectW(self, *_args):
        return self.job

    def SetInformationJobObject(self, *_args):
        return self.set_information

    def AssignProcessToJobObject(self, job, handle):
        self.assigned.append((job, handle))
        return self.assign

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return True

    def hooks(self) -> windows_processes.JobKernelHooks:
        return windows_processes.JobKernelHooks(
            create_job=self.CreateJobObjectW,
            configure_job=self.SetInformationJobObject,
            open_process=self.OpenProcess,
            assign_job=self.AssignProcessToJobObject,
            close_handle=self.CloseHandle,
        )


class WindowsLauncherBehaviors(unittest.TestCase):
    @unittest.skipUnless(platform_api.TARGET == "windows", "Windows console flags")
    def test_windows_console_launch_options_choose_powershell_and_console_flag(self):
        command, options = windows_launch.launch_options(["backend.exe"], "test", None, merge=False, bound=False)
        self.assertEqual(command[:4], ["powershell.exe", "-NoProfile", "-NoExit", "-Command"])
        self.assertEqual(options["creationflags"], launch_util.subprocess.CREATE_NEW_CONSOLE)
        command, options = windows_launch.launch_options(["backend.exe"], "test", None, merge=True, bound=True)
        self.assertEqual(command, ["backend.exe"])
        self.assertEqual(options["creationflags"], 0)

    @unittest.skipUnless(platform_api.TARGET == "windows", "Windows path semantics")
    def test_service_shutdown_ownership_ignores_third_party_document_arguments(self):
        from scripts.launchers import kill_all_services as shutdown

        root = str(project_cfg.BASE_DIR)
        llama_exe = str(project_cfg.component("llamacpp").framework_dir / "llama-server.exe")
        cases = (
            (
                "adobe with workspace document",
                {
                    "name": "AdobeCollabSync.exe",
                    "exe": r"C:\Program Files\Adobe\AdobeCollabSync.exe",
                    "cwd": root,
                    "cmdline": [r"C:\Program Files\Adobe\AdobeCollabSync.exe", root + r"\notes.pdf"],
                },
                False,
            ),
            (
                "adobe with outside cwd",
                {
                    "name": "AdobeCollabSync.exe",
                    "exe": r"C:\Program Files\Adobe\AdobeCollabSync.exe",
                    "cwd": r"C:\Program Files\Adobe",
                    "cmdline": [r"C:\Program Files\Adobe\AdobeCollabSync.exe", root + r"\notes.pdf"],
                },
                False,
            ),
            (
                "project executable",
                {"name": "llama-server.exe", "exe": llama_exe, "cwd": r"C:\Windows\System32", "cmdline": [llama_exe]},
                True,
            ),
            (
                "python running a project script",
                {
                    "name": "python.exe",
                    "exe": r"C:\Program Files\Python\python.exe",
                    "cwd": r"C:\Windows\System32",
                    "cmdline": [r"C:\Program Files\Python\python.exe", str(project_cfg.SCRIPTS_DIR / "launcher.py")],
                },
                True,
            ),
            (
                "python with no workspace reference",
                {
                    "name": "python.exe",
                    "exe": r"C:\Program Files\Python\python.exe",
                    "cwd": r"C:\Program Files\Python",
                    "cmdline": [r"C:\Program Files\Python\python.exe", r"C:\Program Files\Python\tool.py"],
                },
                False,
            ),
        )
        for label, info, expected in cases:
            with self.subTest(label):

                def factory(_pid, details=info):
                    return FakePsutilProcess(details)

                self.assertEqual(shutdown._process_details(4456, process_factory=factory), (info["name"], expected))

    @unittest.skipUnless(platform_api.TARGET == "windows", "Windows path semantics")
    def test_service_shutdown_non_agent_mode_preserves_agent_stack(self):
        from scripts.launchers import kill_all_services as shutdown

        root = str(project_cfg.BASE_DIR)
        pi_cli = str(project_cfg.component("coding_agent/pi").framework_dir / "dist" / "cli.js")
        llama_exe = str(project_cfg.component("llamacpp").framework_dir / "llama-server.exe")
        strata_exe = str(project_cfg.component("strata").framework_dir / "engine" / "strata.exe")
        audio_exe = str(project_cfg.component("speech/both/audiocpp").framework_dir / "vulkan" / "audiocpp_server.exe")
        roots = shutdown._agent_roots()
        ports = shutdown._agent_ports()
        self.assertIn(shutdown.base_cfg.LLAMACPP_SERVICE.port, ports)
        self.assertIn(shutdown.base_cfg.LLAMACPP_SERVICE.internal_port, ports)
        self.assertIn(shutdown.coding_clients.STRATA_SERVICE.port, ports)
        agents = (
            {
                "name": "node.exe",
                "exe": r"C:\Program Files\nodejs\node.exe",
                "cwd": root,
                "cmdline": [r"C:\Program Files\nodejs\node.exe", pi_cli],
            },
            {"name": "llama-server.exe", "exe": llama_exe, "cwd": r"C:\Windows\System32", "cmdline": [llama_exe]},
            {"name": "strata.exe", "exe": strata_exe, "cwd": r"C:\Windows\System32", "cmdline": [strata_exe]},
        )
        for info in agents:
            with self.subTest(info["name"]):
                self.assertTrue(shutdown._is_agent_process(info, roots))
        audio = {"name": "audiocpp_server.exe", "exe": audio_exe, "cwd": root, "cmdline": [audio_exe]}
        self.assertFalse(shutdown._is_agent_process(audio, roots))

    def test_new_terminals_apply_supplied_title_with_safe_powershell_quoting(self):
        for log_file in (None, "C:/logs/it's audio.log"):
            command, _options = windows_launch.launch_options(
                ["C:/tools/it's audio.exe", "hello world"], "AudioCpp Server", log_file, merge=False, bound=False
            )
            self.assertEqual(command[:4], ["powershell.exe", "-NoProfile", "-NoExit", "-Command"])
            self.assertIn("WindowTitle = 'AudioCpp Server'", command[4])
            self.assertIn("'C:/tools/it''s audio.exe' 'hello world'", command[4])
            self.assertEqual("Tee-Object" in command[4], log_file is not None)

    @unittest.skipUnless(platform_api.TARGET == "windows", "Windows job objects")
    def test_job_assignment_closes_process_handle_on_success_and_failure(self):
        for succeeds in (True, False):
            with self.subTest(succeeds=succeeds):
                kernel = FakeKernel(assign=succeeds)
                if succeeds:
                    windows_processes.assign_process_to_job(42, hooks=kernel.hooks(), ensure_job=lambda: 456)
                else:
                    with self.assertRaises(OSError):
                        windows_processes.assign_process_to_job(42, hooks=kernel.hooks(), ensure_job=lambda: 456)
                self.assertEqual(kernel.closed, [123])

    @unittest.skipUnless(platform_api.TARGET == "windows", "Windows job objects")
    def test_job_configuration_failure_closes_unpublished_job(self):
        kernel = FakeKernel(set_information=False)
        before = windows_processes._job_handle
        with self.assertRaises(OSError):
            windows_processes._ensure_job(hooks=kernel.hooks(), handle=None)
        self.assertIs(windows_processes._job_handle, before)
        self.assertEqual(kernel.closed, [456])

    def test_gpu_selects_adapter_used_by_target_process(self):
        samples = [
            {"Path": r"\gpu adapter memory(luid_a_phys_0)\dedicated usage", "Value": 8 * 1024**2},
            {"Path": r"\gpu adapter memory(luid_b_phys_0)\dedicated usage", "Value": 16 * 1024**2},
            {"Path": r"\gpu adapter memory(luid_b_phys_0)\shared usage", "Value": 20 * 1024**2},
            {"Path": r"\gpu process memory(pid_42_luid_b_phys_0)\local usage", "Value": 6 * 1024**2},
            {"Path": r"\gpu process memory(pid_42_luid_b_phys_0)\dedicated usage", "Value": 30 * 1024**2},
        ]
        snapshot = windows_gpu_memory.parse_windows_memory(samples, {42}, {})
        assert snapshot is not None
        self.assertEqual(snapshot.used_mb, 16)
        self.assertEqual(snapshot.process_used_mb, 6)
        self.assertEqual(snapshot.shared_used_mb, 20)


if __name__ == "__main__":
    unittest.main()
