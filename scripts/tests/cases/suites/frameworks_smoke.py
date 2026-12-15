"""Default model-free regressions. `--suite` selects native launcher or backend checks.

at or over this a class total is named at the end of the suite run as a potential bottleneck
"""

import argparse
import contextlib
import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import time
import tomllib
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from scripts.benchmarks.shared.reporting import RunReport
from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.audiocpp import server as audio_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.launchers import launch_util
from scripts.launchers.audiocpp import audiocpp, audiocpp_catalog, audiocpp_proxy
from scripts.launchers.koboldcpp import kobold
from scripts.launchers.llamacpp import llamacpp, llamacpp_coding
from scripts.launchers.runtime import gpu_selection
from scripts.launchers.sdcpp import proxy as sdcpp_proxy
from scripts.launchers.sdcpp import server as sdcpp
from scripts.shared import consent, wait
from scripts.shared.timing import timed
from scripts.shared.wait import http_ready
from scripts.tests.cases.suites import live_frameworks, quick_validation
from scripts.tests.cases.suites.frameworks_smoke_proxy import ProxyHTTP
from scripts.tests.cases.suites.launcher_behaviors import LauncherBehaviors
from scripts.tests.shared.model_checks import requires_model_check
from scripts.tests.shared.model_free import fixture_processes
from scripts.tests.shared.native_suites import SUITES
from scripts.tests.shared.paths import CasePaths, RunPaths
from scripts.tests.shared.process_fixtures import exited_process, running_process


@requires_model_check
class DefaultPaths(unittest.TestCase):
    def test_venv_and_lock(self):
        """the floor comes from pyproject, so bumping the interpreter is one edit and not two."""
        if not project_cfg.VENV_DIR.is_dir():
            self.skipTest("this checkout has no virtual environment")
        self.assertEqual(Path(sys.prefix).resolve(), project_cfg.VENV_DIR.resolve())
        declared = tomllib.loads((project_cfg.BASE_DIR / "pyproject.toml").read_text(encoding="utf-8"))
        floor = declared["project"]["requires-python"].lstrip(">=^~")
        self.assertEqual(sys.version_info[: len(floor.split("."))], tuple(int(part) for part in floor.split(".")))
        lock = tomllib.loads((project_cfg.BASE_DIR / "uv.lock").read_text(encoding="utf-8"))
        for entry in lock.get("package", []):
            name, version = entry.get("name"), entry.get("version")
            if not name or not version:
                continue
            try:
                installed_version = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                continue
            with self.subTest(package=name):
                self.assertEqual(installed_version, version)

    def test_sdcpp_default_files(self):
        for path in (sdcpp.build_dir() / "sd-server.exe", Path(str(base_cfg.SDCPP_SERVER_ARGS["m"]))):
            self.assertTrue(path.is_file(), str(path))
        self.assertTrue(Path(base_cfg.SDCPP_LORA_DIR).is_dir(), base_cfg.SDCPP_LORA_DIR)

    def test_audiocpp_default_files_and_voice(self):
        """a configured default voice must resolve to a clip reference. With none, cloning stays off."""
        self.assertTrue(project_cfg.AUDIOCPP_SERVER_EXE.is_file())
        config = audio_cfg.read(Path(base_cfg.AUDIOCPP_SERVER_ARGS["config"]))
        models = [model for model in config["models"] if model["id"] == speech_cfg.AUDIOCPP_SERVICE.model]
        self.assertEqual(len(models), 1, "default audio model must exist in server.json")
        self.assertTrue(Path(models[0]["path"]).is_file(), models[0]["path"])
        reference = audiocpp_catalog.resolve_voice_ref(speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value)
        if speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value:
            self.assertIsNotNone(reference, "configured default voice has no reference clip")
        else:
            self.assertIsNone(reference)

    def test_llamacpp_coding_default_files(self):
        conf = llamacpp.LlamaConfig()
        for path in (
            conf.exe,
            conf.model,
            conf.ini_path,
            coding_clients.LITTLECODER_CLIENT.entry,
            coding_clients.PI_CLIENT.entry,
        ):
            self.assertTrue(path.is_file(), str(path))
        self.assertIsNotNone(shutil.which(coding_clients.PI_CLIENT.runtime_cmd), "JS runtime missing")
        self.assertTrue(conf.get_ini(), "default INI is empty or unreadable")

    def test_kobold_default_files(self):
        for path in (
            speech_cfg.KOBOLDCPP_SERVICE.exe,
            speech_cfg.KOBOLDCPP_SERVICE.config,
            speech_cfg.kobold_chat_model_path(),
        ):
            self.assertTrue(path.is_file(), str(path))

    def test_dsh_default_files(self):
        for path in (coding_clients.DEEPSEEK_CLIENT.exe, coding_clients.DEEPSEEK_CLIENT.patch_path()):
            self.assertTrue(path.is_file(), str(path))


class DefaultPorts(unittest.TestCase):
    """Port ownership is this repository's config, so it runs without a model check."""

    def test_ports_are_distinct(self):
        ports = [base_cfg.LLAMACPP_SERVICE.port, base_cfg.LLAMACPP_SERVICE.internal_port, live_frameworks.kobold_port()]
        for service in (base_cfg.SDCPP_SERVICE, speech_cfg.AUDIOCPP_SERVICE):
            ports.extend((service.port, service.internal_port))
        self.assertEqual(len(ports), len(set(ports)), "default ports collide")


class LaunchCommands(unittest.TestCase):
    def test_llama_warmup_after_readiness(self):
        conf = llamacpp.LlamaConfig()
        with (
            patch.object(llamacpp, "launch_process", autospec=True) as spawn,
            patch.object(llamacpp, "LlamaMonitor", autospec=True) as monitor,
            patch.object(llamacpp, "trigger_preload", autospec=True) as preload,
            patch.object(llamacpp, "kill_process_tree"),
            patch.object(gpu_selection, "discrete_device_id", return_value="Vulkan0"),
        ):
            monitor.return_value.log_file = CasePaths(__file__).new_run().temp / "warmup-regression-unused.log"
            monitor.return_value.wait_ready.return_value = True
            spawn.return_value.poll.return_value = None
            llamacpp.launch(conf=conf)
            cmd = spawn.call_args.args[0]
            self.assertIn("scripts.launchers.llamacpp.llamacpp_terminal", cmd)
            self.assertNotIn("report_vram", spawn.call_args.kwargs)
            self.assertEqual(preload.call_args.kwargs["url"], base_cfg.llama_base_url(conf.port) + "/chat/completions")
            self.assertEqual(preload.call_args.kwargs["payload"]["model"], conf.alias)
            self.assertEqual(preload.call_args.kwargs["payload"]["max_tokens"], 1)
            self.assertFalse(preload.call_args.kwargs["background"])
            preload.reset_mock()
            monitor.return_value.wait_ready.return_value = False
            with self.assertRaises(TimeoutError):
                llamacpp.launch(conf=conf)
            preload.assert_not_called()

    def test_sdcpp_backend_port_and_extra_args(self):
        with patch.object(sdcpp, "launch_process", autospec=True) as spawn:
            sdcpp.launch(port=base_cfg.SDCPP_SERVICE.internal_port, extra_args=["--threads", "2"])
        cmd = spawn.call_args.args[0]
        self.assertEqual(cmd[0], str(sdcpp.build_dir() / "sd-server.exe"))
        self.assertEqual(cmd[cmd.index("--listen-port") + 1], str(base_cfg.SDCPP_SERVICE.internal_port))
        self.assertEqual(cmd[-2:], ["--threads", "2"])
        self.assertTrue(spawn.call_args.kwargs["env"]["PATH"].startswith(str(sdcpp.build_dir())))

    def test_sdcpp_vulkan_selection_does_not_inject_rocm_runtime(self):
        with patch.object(sdcpp, "launch_process", autospec=True) as spawn:
            sdcpp.launch(extra_args=["--build", "vulkan", "--threads", "2"])
        command = spawn.call_args.args[0]
        self.assertEqual(command[0], str(base_cfg.SDCPP_BUILDS["vulkan"] / "sd-server.exe"))
        self.assertNotIn("--build", command)
        self.assertEqual(command[-2:], ["--threads", "2"])
        self.assertTrue(spawn.call_args.kwargs["env"]["PATH"].startswith(str(base_cfg.SDCPP_BUILDS["vulkan"])))

    def test_sdcpp_q4_profile_selects_actual_file_and_runtime_label(self):
        original = base_cfg.SDCPP_SERVICE.model
        with (
            patch.object(base_cfg, "SDCPP_SERVICE", replace(base_cfg.SDCPP_SERVICE)),
            patch.object(sdcpp, "launch_process", autospec=True) as spawn,
        ):
            sdcpp.launch(extra_args=["--model-profile", "nova3d-q4"])
            command = spawn.call_args.args[0]
            self.assertNotIn("--model-profile", command)
            self.assertEqual(command[command.index("-m") + 1], base_cfg.SDCPP_MODELS["nova3d-q4"])
            self.assertEqual(base_cfg.SDCPP_SERVICE.model, "nova3d-q4")
        self.assertEqual(base_cfg.SDCPP_SERVICE.model, original)

    def test_audio_backend_port_and_default_model(self):
        with patch.object(audiocpp, "launch_process", autospec=True) as spawn:
            audiocpp.launch(port=speech_cfg.AUDIOCPP_SERVICE.internal_port, report_vram=False)
        cmd = spawn.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--port") + 1], str(speech_cfg.AUDIOCPP_SERVICE.internal_port))
        self.assertEqual(cmd[cmd.index("--model") + 1], speech_cfg.AUDIOCPP_SERVICE.model)
        self.assertFalse(spawn.call_args.kwargs["report_vram"])

    def test_sdcpp_proxy_wiring(self):
        with contextlib.ExitStack() as stack:
            kill = stack.enter_context(patch.object(sdcpp_proxy, "prepare_service_port", autospec=True))
            backend = stack.enter_context(patch.object(sdcpp, "launch", autospec=True))
            stack.enter_context(patch.object(sdcpp_proxy, "_trigger_sdcpp_preload", autospec=True))
            proxy = stack.enter_context(patch.object(sdcpp_proxy, "run_json_proxy", autospec=True))
            stack.enter_context(patch.object(sys, "argv", ["sdcpp_proxy"]))
            sdcpp_proxy.launch_proxy()
        kill.assert_called_once_with(base_cfg.SDCPP_SERVICE.port, "SdCpp Proxy")
        self.assertEqual(backend.call_args.kwargs["port"], base_cfg.SDCPP_SERVICE.internal_port)
        self.assertEqual(proxy.call_args.args[1], f"http://127.0.0.1:{base_cfg.SDCPP_SERVICE.internal_port}")
        self.assertIs(proxy.call_args.kwargs["on_response"], sdcpp.save_generated_images)

    def test_audio_proxy_wiring(self):
        with contextlib.ExitStack() as stack:
            kill = stack.enter_context(patch.object(audiocpp_proxy, "prepare_service_port", autospec=True))
            backend = stack.enter_context(patch.object(audiocpp, "launch", autospec=True))
            stack.enter_context(patch.object(audiocpp_proxy, "get_gpu_memory_snapshot", autospec=True))
            stack.enter_context(patch.object(audiocpp_proxy, "_trigger_audiocpp_preload", autospec=True))
            proxy = stack.enter_context(patch.object(audiocpp_proxy, "run_tts_json_proxy", autospec=True))
            stack.enter_context(patch.object(sys, "argv", ["audiocpp_proxy"]))
            audiocpp_proxy.launch_proxy()
        kill.assert_called_once_with(speech_cfg.AUDIOCPP_SERVICE.port, "AudioCpp Proxy")
        self.assertEqual(backend.call_args.kwargs["port"], speech_cfg.AUDIOCPP_SERVICE.internal_port)
        self.assertEqual(proxy.call_args.args[1], f"http://127.0.0.1:{speech_cfg.AUDIOCPP_SERVICE.internal_port}")
        self.assertIs(proxy.call_args.kwargs["transform"], audiocpp_proxy._transform)

    def test_llama_ini_overrides_and_alias(self):
        conf = llamacpp.LlamaConfig(ini_overrides={"ctx-size": "4096", "temperature": "0.25"})
        cmd = conf.build_cmd(llamacpp.DRY_RUN_LOG_FILE)
        self.assertEqual(cmd[cmd.index("--alias") + 1], conf.model.stem)
        self.assertEqual(cmd[cmd.index("--temperature") + 1], "0.25")
        self.assertEqual(cmd[cmd.index("--ctx-size") + 1], "4096")

    def test_pi_default_client_command(self):
        with CasePaths(__file__).temporary_directory() as folder, contextlib.ExitStack() as stack:
            stack.enter_context(
                patch.object(
                    coding_clients, "PI_CLIENT", replace(coding_clients.PI_CLIENT, agent_dir=Path(folder) / "agent")
                )
            )
            stack.enter_context(patch.object(llamacpp, "launch", autospec=True))
            run = stack.enter_context(patch.object(llamacpp_coding.subprocess, "run", autospec=True))
            stack.enter_context(patch.object(sys, "argv", ["llamacpp_coding"]))
            llamacpp_coding.main()
            cmd = run.call_args.args[0]
            self.assertEqual(cmd[:2], [coding_clients.PI_CLIENT.runtime_cmd, str(coding_clients.PI_CLIENT.entry)])
            self.assertEqual(cmd[cmd.index("--model") + 1], llamacpp.LlamaConfig().alias)
            settings = json.loads((coding_clients.PI_CLIENT.agent_dir / "settings.json").read_text(encoding="utf-8"))
            self.assertIn("+codemode", settings["defaultTools"])
            self.assertIn(coding_clients.PI_CLIENT.packages[0].as_posix(), settings["packages"])
            self.assertEqual(run.call_args.kwargs["cwd"], project_cfg.BASE_DIR)
            self.assertEqual(
                run.call_args.kwargs["env"]["PI_CODING_AGENT_DIR"], str(coding_clients.PI_CLIENT.agent_dir)
            )
            self.assertTrue(run.call_args.kwargs["check"])

    def test_kobold_native_config_and_cli_launch(self):
        """the chat stack asks for no transcription, so the built-in Whisper weight stays off."""
        original = speech_cfg.KOBOLDCPP_SERVICE.config.read_bytes()
        with (
            CasePaths(__file__).temporary_directory() as folder,
            patch.object(kobold, "LOG_DIR", Path(folder)),
            patch.object(project_cfg, "GENERATED_DIR", Path(folder) / "generated"),
            patch.object(kobold, "launch_process", autospec=True) as spawn,
        ):
            _, config_path, _ = kobold.start_kobold()
            command = spawn.call_args.args[0]
            self.assertEqual(config_path, speech_cfg.KOBOLDCPP_SERVICE.config)
            generated = Path(command[command.index("--config") + 1])
            self.assertEqual(
                generated, Path(folder) / "generated" / "shared" / "configs" / speech_cfg.KOBOLDCPP_SERVICE.config.name
            )
            self.assertNotIn("{AI_ROOT}", generated.read_text(encoding="utf-8"))
            self.assertEqual(command[command.index("--model") + 1], str(speech_cfg.kobold_chat_model_path()))
            self.assertEqual(command[command.index("--port") + 1], str(speech_cfg.KOBOLDCPP_KCPPS_ARGS["port"]))
            self.assertEqual(command[command.index("--usevulkan") + 1], "0")
            self.assertNotIn("--whispermodel", command)
            self.assertEqual(
                speech_cfg.KOBOLDCPP_SERVICE.config.read_text(encoding="utf-8").count('"whispermodel": ""'), 1
            )
            self.assertNotIn("--cli", command)
            self.assertTrue((Path(folder) / "generated").exists())
        self.assertEqual(speech_cfg.KOBOLDCPP_SERVICE.config.read_bytes(), original)

    def test_kobold_admin_password_comes_from_environment(self):
        with patch.object(speech_cfg, "KOBOLDCPP_ADMIN_PASSWORD", "local-secret"):
            command = kobold.server_command()
            self.assertEqual(command[command.index("--adminpassword") + 1], "local-secret")
        with patch.object(speech_cfg, "KOBOLDCPP_ADMIN_PASSWORD", ""):
            self.assertNotIn("--adminpassword", kobold.server_command())

    def test_kobold_external_transcription_omits_whispermodel_flag(self):
        engines = (
            profile_cfg.AsrStartupEngine.AUDIOCPP,
            profile_cfg.AsrStartupEngine.NEMO,
            profile_cfg.AsrStartupEngine.WHISPER_VULKAN,
            profile_cfg.AsrStartupEngine.QWEN3_ASR,
            profile_cfg.AsrStartupEngine.PARAKEET_V3,
        )
        for engine in engines:
            with (
                self.subTest(engine=engine),
                patch.object(speech_cfg.KOBOLDCPP_SERVICE, "transcription_engine", engine),
            ):
                command = kobold.server_command()
                self.assertNotIn("--whispermodel", command)
                for index, token in enumerate(command):
                    if token.startswith("--") and index + 1 < len(command):
                        self.assertNotEqual(command[index + 1], "", f"{token} has an empty value")

    def test_kobold_without_a_transcription_engine_loads_no_whisper_model(self):
        with patch.object(speech_cfg.KOBOLDCPP_SERVICE, "transcription_engine", None):
            command = kobold.server_command()
        self.assertNotIn("--whispermodel", command)

    def test_kobold_embedded_engine_keeps_the_built_in_whisper_model(self):
        with patch.object(speech_cfg.KOBOLDCPP_SERVICE, "transcription_engine", profile_cfg.AsrStartupEngine.EMBEDDED):
            command = kobold.server_command()
        self.assertEqual(
            command[command.index("--whispermodel") + 1], str(speech_cfg.KOBOLDCPP_KCPPS_ARGS["whispermodel"])
        )

    def test_kobold_opens_localhost_proxy_only_after_page_is_ready(self):
        with (
            patch.object(kobold, "http_ready", side_effect=[False, True, True]) as probe,
            patch.object(kobold.time, "sleep"),
            patch.object(kobold, "open_browser") as browser,
        ):
            kobold.open_streaming_ui()
        url = f"http://localhost:{speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_port}"
        backend_url = f"http://127.0.0.1:{speech_cfg.KOBOLDCPP_KCPPS_ARGS['port']}/"
        self.assertEqual([call.args[0] for call in probe.call_args_list], [backend_url, backend_url, url])
        browser.assert_called_once_with(url)

    def test_kobold_without_proxy_preserves_native_browser_setting(self):
        with patch.object(speech_cfg.KOBOLDCPP_SERVICE, "streaming_ui", False):
            command = kobold.server_command()
        self.assertNotIn("--launch", command)
        self.assertNotIn("--cli", command)

    def test_kobold_main_does_not_remove_native_base_on_exit(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "base.kcpps"
            path.write_text("{}", encoding="utf-8")
            process = exited_process()
            with (
                patch.object(kobold, "start_kobold", return_value=(process, path, Path(folder) / "log")),
                patch.object(kobold, "print_summary"),
                patch.object(kobold.time, "sleep"),
                patch.object(speech_cfg.KOBOLDCPP_SERVICE, "streaming_ui", False),
                patch.object(speech_cfg.KOBOLDCPP_SERVICE, "model", speech_cfg.KOBOLDCPP_SERVICE.model),
                patch.object(speech_cfg.AUDIOCPP_SERVICE, "enabled", False),
                patch.object(base_cfg.SDCPP_SERVICE, "enabled", False),
            ):
                kobold.main(["--model", "llamacpp/gemma-4-E4B-it-IQ4_XS"])
                command = kobold.server_command("shared")
                self.assertEqual(
                    command[command.index("--model") + 1],
                    str(project_cfg.LLMS_MULTILINGUAL_MODELS_DIR / "gemma-4-E4B-it-IQ4_XS.gguf"),
                )
                self.assertNotIn("--whispermodel", command)
            self.assertEqual(path.read_text(), "{}")

    def test_spawn_environment_and_extra_args(self):
        process = running_process(pid=12345)
        with patch.object(launch_util.subprocess, "Popen", autospec=True, return_value=process) as spawn:
            launch_util.launch_module(
                "scripts.launchers.audiocpp.audiocpp_proxy",
                "test",
                mode=base_cfg.ConsoleTerminalLaunchMode.SPLIT_INDEPENDENT,
                extra_args=["--threads", "2"],
            )
        cmd = spawn.call_args.args[0]
        if sys.platform == "win32":
            self.assertEqual(cmd[:4], ["powershell.exe", "-NoProfile", "-NoExit", "-Command"])
            self.assertTrue(cmd[-1].endswith("'--threads' '2'"))
        else:
            self.assertEqual(cmd[-2:], ["--threads", "2"])
        for name in ("TEMP", "TMP", "TMPDIR"):
            self.assertEqual(spawn.call_args.kwargs["env"][name], str(base_cfg.LAUNCH.temp_dir))

    def test_live_worker_uses_existing_launchers(self):
        for name, module in (
            ("sdcpp", sdcpp_proxy),
            ("audiocpp", audiocpp_proxy),
            ("llamacpp", llamacpp_coding),
            ("kobold", kobold),
        ):
            with (
                self.subTest(framework=name),
                patch.object(module, "main", autospec=True) as launch,
                patch.object(base_cfg.LAUNCH, "console_terminal_mode"),
                patch.object(sys, "argv", ["test"]),
                patch.object(launch_util, "kill_processes_on_ports"),
            ):
                live_frameworks.launch_worker(name)
                launch.assert_called_once_with()
                self.assertEqual(base_cfg.LAUNCH.console_terminal_mode, base_cfg.ConsoleTerminalLaunchMode.MERGE)
                self.assertEqual(sys.argv[1:], ["--client", "none"] if name == "llamacpp" else [])

    def test_merge_logging_launches_executable_directly(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "backend.log"
            process = running_process(pid=12345)
            with (
                patch.object(launch_util.subprocess, "Popen", autospec=True, return_value=process) as spawn,
                patch.object(launch_util, "assign_process_to_job"),
            ):
                launch_util.launch_process(
                    ["backend.exe", "--config", "test.json"],
                    "test",
                    mode=base_cfg.ConsoleTerminalLaunchMode.MERGE,
                    log_file=str(path),
                )
            self.assertEqual(spawn.call_args.args[0], ["backend.exe", "--config", "test.json"])
            self.assertEqual(spawn.call_args.kwargs["stdout"].name, str(path))
            self.assertIs(spawn.call_args.kwargs["stdout"], spawn.call_args.kwargs["stderr"])

    @unittest.skipUnless(sys.platform == "win32", "Windows job-object lifecycle")
    @fixture_processes()
    def test_kill_on_close_job_stops_descendants(self):
        """harmless fixture processes only. No production ports are touched."""
        import psutil

        code = (
            "import os, subprocess, sys; from scripts.launchers import launch_util; "
            "launch_util.assign_process_to_job(os.getpid()); "
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
            "print(child.pid, flush=True); sys.stdin.buffer.read()"
        )
        worker = subprocess.Popen(
            [sys.executable, "-c", code],
            cwd=project_cfg.BASE_DIR,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        child_pid = None
        try:
            assert worker.stdout is not None and worker.stdin is not None
            child_pid = int(worker.stdout.readline().strip())
            worker.stdin.close()
            worker.wait(timeout=5)
            self.assertEqual(worker.returncode, 0)
            with contextlib.suppress(psutil.NoSuchProcess):
                psutil.Process(child_pid).wait(timeout=5)
            self.assertFalse(psutil.pid_exists(child_pid), "worker job left its child process running")
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.wait(timeout=5)
            if child_pid is not None and psutil.pid_exists(child_pid):
                psutil.Process(child_pid).kill()
                psutil.Process(child_pid).wait(timeout=5)
            for pipe in (worker.stdin, worker.stdout, worker.stderr):
                if pipe is not None:
                    pipe.close()


def answer(status: int) -> requests.Response:
    """A real response object, so raise_for_status behaves as it does against a server."""
    response = requests.Response()
    response.status_code = status
    response.url = "http://backend/health"
    return response


class StateAndReadiness(unittest.TestCase):
    def test_readiness_only_suppresses_expected_backend_unavailability(self):
        for error in (requests.ConnectionError("refused"), requests.Timeout("slow")):
            with self.subTest(error=error), patch.object(wait.requests, "get", side_effect=error):
                self.assertFalse(http_ready("http://backend/health", strict=True))
        for status in (502, 503, 504):
            with self.subTest(status=status), patch.object(wait.requests, "get", return_value=answer(status)):
                self.assertFalse(http_ready("http://backend/health", strict=True))
        for status in (404, 500):
            with (
                self.subTest(status=status),
                patch.object(wait.requests, "get", return_value=answer(status)),
                self.assertRaises(requests.HTTPError),
            ):
                http_ready("http://backend/health", strict=True)
        with patch.object(wait.requests, "get", return_value=answer(200)):
            self.assertTrue(http_ready("http://backend/health", strict=True))

    def test_warmup_unexpected_errors_propagate(self):
        with (
            patch.object(launch_util.requests, "post", side_effect=ValueError("bad request")),
            self.assertRaisesRegex(ValueError, "bad request"),
        ):
            launch_util.trigger_preload(True, "test", "http://backend/speech", {}, background=False)

    def test_warmup_waits_for_backend_then_posts_the_payload(self):
        health = Mock(status_code=200, ok=True)
        audio = Mock(status_code=200, ok=True)
        seen: list[str] = []

        def completed():
            seen.append("done")

        with (
            patch.object(wait.requests, "get", side_effect=[requests.ConnectionError("refused"), health, health]),
            patch.object(launch_util.requests, "post", return_value=audio) as posted,
            patch.object(launch_util.time, "sleep"),
        ):
            launch_util.trigger_preload(
                True,
                "test",
                "http://proxy/speech",
                {"text": "hi"},
                completed,
                background=False,
                ready_url="http://backend/health",
            )
        self.assertEqual(seen, ["done"])
        self.assertEqual(posted.call_args.args[0], "http://proxy/speech")
        self.assertEqual(posted.call_args.kwargs["json"], {"text": "hi"})

    def test_pi_migration_preserves_local_changes(self):
        with CasePaths(__file__).temporary_directory() as folder:
            old, new = Path(folder) / "old", Path(folder) / "new"
            (old / "sessions").mkdir(parents=True)
            (old / "settings.json").write_text('{"theme":"dark"}', encoding="utf-8")
            (old / "sessions" / "history.jsonl").write_text("history", encoding="utf-8")
            with (
                patch.dict(os.environ, {"PI_CODING_AGENT_DIR": str(old), "LITTLE_CODER_BASH_ALLOW": "custom-command"}),
                patch.object(coding_clients, "PI_CLIENT", replace(coding_clients.PI_CLIENT, agent_dir=new)),
            ):
                env = llamacpp_coding.prepare_pi_env()
                self.assertIn("custom-command", env["LITTLE_CODER_BASH_ALLOW"])
                self.assertEqual((new / "sessions" / "history.jsonl").read_text(), "history")
                (new / "settings.json").write_text('{"theme":"light"}', encoding="utf-8")
                llamacpp_coding.prepare_pi_env()
                self.assertEqual(json.loads((new / "settings.json").read_text())["theme"], "light")
                self.assertEqual(os.environ["PI_CODING_AGENT_DIR"], str(old))
                for extension in coding_clients.PI_CLIENT.extensions:
                    self.assertEqual((new / "extensions" / extension.name).read_bytes(), extension.read_bytes())

    def test_health_polling_waits_for_real_success(self):
        with patch.object(launch_util, "backend_running", side_effect=[False, False, True]) as health:
            self.assertTrue(launch_util.wait_for_backend(12345, 1, interval_s=0))
            self.assertEqual(health.call_count, 3)
        self.assertFalse(launch_util.wait_for_backend(12345, 0))


class RunTotals(unittest.TestCase):
    def test_slow_classes_sum_per_test_durations_by_class(self):
        seconds = {
            "tests/test_a.py::Alpha::test_one": 2.4,
            "tests/test_a.py::Alpha::test_two": 2.2,
            "tests/test_b.py::Beta::test_one": 0.5,
            "tests/test_b.py::Gamma::test_one": 5.0,
            "tests/test_b.py::Delta::test_one": 3.0,
        }
        self.assertEqual(slow_classes(seconds), [("Gamma", 5.0), ("Alpha", 4.6)])

    def test_a_clean_run_counts_tests_as_passed_minus_skips(self):
        outcomes = [("passed", "a", ""), ("passed", "b", ""), ("skipped", "c", "reason")]
        self.assertEqual(run_totals(3, 0, outcomes), {"tests": 3, "passed": 2, "skipped": 1, "failed": 0})

    def test_failures_and_errors_both_count_as_failed(self):
        outcomes = [("passed", "a", ""), ("failure", "b", ""), ("error", "c", "")]
        self.assertEqual(run_totals(3, 2, outcomes), {"tests": 3, "passed": 1, "skipped": 0, "failed": 2})


class _Tee:
    """Mirror runner output to the console and the regression log."""

    def __init__(self, *streams) -> None:
        self._streams = streams

    def write(self, data: str) -> int:
        for stream in self._streams:
            stream.write(data)
        return len(data)

    def flush(self) -> None:
        for stream in self._streams:
            stream.flush()

    def isatty(self) -> bool:
        return False

    def __getattr__(self, name: str):
        """pytest reads stream attributes such as encoding and errors."""
        return getattr(self._streams[0], name)


def _run_native_suite(suite: str, live_target: str | None, probe_names: list[str], yes: bool = False) -> int:
    names: list[str] = list(live_frameworks.LAUNCHER_TARGETS) if live_target in (None, "all") else [live_target]
    title = {"launchers": "Live Launchers", "backends": "Live Backends", "all": "Live All"}[suite]
    previous_title = os.environ.get("AI_TEST_TITLE")
    os.environ["AI_TEST_TITLE"] = title
    launch_util.set_console_title(title)
    try:
        if suite == "backends":
            return 0 if quick_validation.run_probes(probe_names, yes) else 1
        if suite == "launchers":
            return 0 if live_frameworks.run_live(names) else 1
        launchers_ok = live_frameworks.run_live(names)
        backends_ok = quick_validation.run_probes(probe_names, yes)
        return 0 if launchers_ok and backends_ok else 1
    except RuntimeError as error:
        print(f"[REFUSE] {error}", file=sys.stderr)
        return 2
    finally:
        launch_util.set_console_title(title)
        if previous_title is None:
            os.environ.pop("AI_TEST_TITLE", None)
        else:
            os.environ["AI_TEST_TITLE"] = previous_title


DEFAULT_CLASSES: tuple[type[unittest.TestCase], ...] = (
    DefaultPaths,
    DefaultPorts,
    LaunchCommands,
    StateAndReadiness,
    ProxyHTTP,
    LauncherBehaviors,
    RunTotals,
)


def main(extra_classes: tuple[type[unittest.TestCase], ...] = (), reason: str = "") -> int:
    """the caller's classes are the whole run when it has some. A direct call keeps the default block.

    guard the tests themselves against accidental process/port side effects
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=SUITES, help="native suite to run: launcher wiring, backend probes, or both")
    parser.add_argument(
        "--live",
        choices=(*live_frameworks.LAUNCHER_TARGETS, "all"),
        help="launcher target for --suite launchers/all (default: all)",
    )
    parser.add_argument(
        "--only",
        nargs="+",
        choices=tuple(quick_validation.PROBES),
        default=list(quick_validation.PROBES),
        help="probe target for --suite backends/all (default: all)",
    )
    parser.add_argument("--timeout", type=float, default=300, help="live startup/generation timeout in seconds")
    parser.add_argument(
        "--with-regressions", action="store_true", help="run the model-free suite before the native suite"
    )
    parser.add_argument("--ini-set", action="append", default=[], help=argparse.SUPPRESS)
    parser.add_argument("--all", action="store_true", help="run every test class, not just the ones the change reaches")
    parser.add_argument("--worker", choices=live_frameworks.WORKER_TARGETS, help=argparse.SUPPRESS)
    consent.flag(parser)
    args = parser.parse_args()
    live_frameworks.live_timeout = args.timeout
    if args.worker:
        return live_frameworks.worker_main(args.worker, args.ini_set)
    native_suite = args.suite or ("launchers" if args.live else None)
    if native_suite and not args.with_regressions:
        return _run_native_suite(native_suite, args.live, args.only, args.yes)
    classes = extra_classes or DEFAULT_CLASSES
    output = CasePaths(__file__).new_run()
    report = RunReport(
        "default regressions",
        "model-free",
        settings={
            "test_mode": "model_free",
            "checks": ["mocked_unit", "loopback_integration", "local_assets"],
            "reason": reason or "every class",
            "native_suite_after_regressions": native_suite,
        },
    )
    report.save(output)
    log_path = output.logs / f"regression_{time.time_ns()}.log"
    return _run_regressions(classes, output, report, log_path, native_suite, args.live, args.only)


class _PytestRun:
    """Collect per-test durations and outcomes the report files already record."""

    def __init__(self) -> None:
        self.seconds: dict[str, float] = {}
        self.outcomes: list[tuple[str, str, str]] = []
        self.collected = 0
        self.failed = 0

    def pytest_sessionfinish(self, session, exitstatus) -> None:
        """pytest 9 fills testscollected at session finish, not when collection ends."""
        self.collected = session.testscollected
        self.failed = session.testsfailed

    def pytest_runtest_logreport(self, report) -> None:
        self.seconds[report.nodeid] = self.seconds.get(report.nodeid, 0.0) + report.duration
        if report.skipped:
            self.outcomes.append(("skipped", report.nodeid, str(report.longrepr)))
        elif report.failed:
            status = "failure" if report.when == "call" else "error"
            self.outcomes.append((status, report.nodeid, report.longreprtext))
        elif report.when == "call" and report.passed:
            self.outcomes.append(("passed", report.nodeid, ""))


def run_totals(collected: int, failed: int, outcomes: list[tuple[str, str, str]]) -> dict[str, int]:
    """Counts a finished run, so the artifact states them instead of a terminal line that scrolls away."""
    skipped = sum(1 for status, _, _ in outcomes if status == "skipped")
    return {"tests": collected, "passed": collected - failed - skipped, "skipped": skipped, "failed": failed}


SLOW_CLASS_SECONDS = 4.0


def slow_classes(
    seconds: dict[str, float], floor: float = SLOW_CLASS_SECONDS, limit: int = 5
) -> list[tuple[str, float]]:
    """Per-class totals from per-test durations, slowest first, at or over the floor."""
    totals: dict[str, float] = {}
    for nodeid, took in seconds.items():
        parts = nodeid.split("::")
        name = parts[1] if len(parts) > 1 else nodeid
        totals[name] = totals.get(name, 0.0) + took
    ranked = sorted(
        ((name, round(total, 1)) for name, total in totals.items() if total >= floor),
        key=lambda pair: pair[1],
        reverse=True,
    )
    return ranked[:limit]


def _node_ids(classes: tuple[type[unittest.TestCase], ...]) -> list[str]:
    """Explicit class selection: unregistered modules must never be collected."""
    ids = []
    for test_class in classes:
        module = sys.modules[test_class.__module__]
        source = Path(str(module.__file__)).as_posix()
        ids.append(f"{source}::{test_class.__qualname__}")
    return ids


def _run_regressions(
    classes: tuple[type[unittest.TestCase], ...],
    output: RunPaths,
    report: RunReport,
    log_path: Path,
    native_suite: str | None,
    live: str | None,
    only: list[str],
) -> int:
    """Run the registered classes through pytest, inside the model-free process guards.

    one file states the outcome, so nobody has to re-run the suite to read a count that scrolled past
    """
    import pytest

    from scripts.tests.shared.model_free import model_free_boundary

    started = time.perf_counter()
    runner = _PytestRun()
    console_out, console_err = sys.stdout, sys.stderr
    with log_path.open("w", encoding="utf-8") as log:
        tee_out, tee_err = _Tee(console_out, log), _Tee(console_err, log)
        with (
            model_free_boundary(),
            contextlib.redirect_stdout(tee_out),
            contextlib.redirect_stderr(tee_err),
            patch.object(launch_util, "kill_processes_on_ports", side_effect=AssertionError("unmocked port kill")),
            patch.object(
                launch_util, "assign_process_to_job", side_effect=AssertionError("unmocked process assignment")
            ),
        ):
            code = pytest.main(
                ["-q", "-s", "-rs", "--no-header", "--tb=short", "-p", "no:cacheprovider", *_node_ids(classes)],
                plugins=[runner],
            )
    (output.artifacts / "timings.json").write_text(json.dumps(runner.seconds, indent=2), encoding="utf-8")
    summary_lines: list[str] = []
    for status, test_id, detail in runner.outcomes:
        if status == "passed":
            continue
        summary_lines.append(f"{status.upper()}: {test_id}\n{detail}\n")
        report.results.append(
            {"test": test_id, "status": status, "message": detail.strip().splitlines()[-1] if detail.strip() else ""}
        )
    (output.artifacts / "unittest.txt").write_text("\n".join(summary_lines), encoding="utf-8")
    report.status = "completed" if code == 0 else "failed"
    if code:
        report.error = f"{sum(1 for status, _, _ in runner.outcomes if status == 'failure')} failures, "
        report.error += f"{sum(1 for status, _, _ in runner.outcomes if status == 'error')} errors"
    report.save(output)
    totals = run_totals(runner.collected, runner.failed, runner.outcomes)
    summary = {
        "status": report.status,
        "reason": report.settings.get("reason"),
        "seconds": round(time.perf_counter() - started, 1),
        "test_classes": len(classes),
        **totals,
        "artifacts": str(output.artifacts),
        "failures": str(output.artifacts / "unittest.txt"),
        "log": str(log_path),
    }
    (output.artifacts / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(
        f"[SUITE] {totals['passed']} passed, {totals['skipped']} skipped, {totals['failed']} failed "
        f"in {summary['seconds']} s ({len(classes)} classes)"
    )
    slow = slow_classes(runner.seconds)
    if slow:
        print("[SUITE] slow: " + ", ".join(f"{name} {secs:.1f}s" for name, secs in slow))
    print(f"[OUTPUT] {output.artifacts}")
    print(f"[LOG] regression details: {log_path}")
    print(f"[LOG] failure details: {output.artifacts / 'unittest.txt'}")
    if code:
        return 1
    if native_suite:
        return _run_native_suite(native_suite, live, only)
    print("[NEXT] run bat/checks/test_live_launchers.bat or test_live_backends.bat")
    return 0


if __name__ == "__main__":
    with timed("shared/frameworks_smoke"):
        raise SystemExit(main())
