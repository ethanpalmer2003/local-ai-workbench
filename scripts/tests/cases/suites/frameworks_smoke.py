"""Default model-free regressions. `--suite` selects native launcher or backend checks.

at or over this a class total is named at the end of the
suite run as a potential bottleneck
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
from types import SimpleNamespace
from typing import Any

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
from scripts.launchers.sdcpp import proxy as sdcpp_proxy
from scripts.launchers.sdcpp import server as sdcpp
from scripts.shared import consent
from scripts.shared.platform import api as platform_api
from scripts.shared.timing import timed
from scripts.shared.wait import http_ready
from scripts.tests.cases.suites import live_frameworks, quick_validation
from scripts.tests.cases.suites.frameworks_smoke_proxy import ProxyHTTP
from scripts.tests.cases.suites.launcher_behaviors import LauncherBehaviors
from scripts.tests.cases.suites.smoke_reporting import _PytestRun, _Tee, run_totals, skipped_lines, slow_classes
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
        with CasePaths(__file__).temporary_directory() as folder:
            spawned: list[tuple[list[str], dict[str, object]]] = []
            waits = [True, False]

            def spawn(command: list[str], **kwargs: object) -> Any:
                spawned.append((command, kwargs))
                return running_process(pid=12345)

            class Monitor:
                def __init__(self, log_file: Path) -> None:
                    self.log_file = log_file

                def wait_ready(self, _port: int, _process: object) -> bool:
                    return waits.pop(0)

            preloads: list[dict[str, object]] = []

            def preload(*_args: object, **kwargs: object) -> None:
                preloads.append(kwargs)

            killed: list[int] = []

            def start() -> None:
                llamacpp.launch(
                    conf=conf,
                    log_dir=Path(folder),
                    launch_process_fn=spawn,
                    monitor_factory=Monitor,
                    kill_tree=killed.append,
                    gpu_device_id=lambda _exe: "Vulkan0",
                    preload_fn=preload,
                )

            start()
            cmd = spawned[0][0]
            self.assertIn("scripts.launchers.llamacpp.llamacpp_terminal", cmd)
            self.assertNotIn("report_vram", spawned[0][1])
            payload = preloads[0]["payload"]
            assert isinstance(payload, dict)
            self.assertEqual(preloads[0]["url"], base_cfg.llama_base_url(conf.port) + "/chat/completions")
            self.assertEqual(payload["model"], conf.alias)
            self.assertEqual(payload["max_tokens"], 1)
            self.assertFalse(preloads[0]["background"])
            preloads.clear()
            with self.assertRaises(TimeoutError):
                start()
            self.assertEqual(preloads, [])
            self.assertEqual(killed, [12345])

    def _sdcpp_command(
        self,
        *,
        port: int | None = None,
        extra_args: list[str] | None = None,
        service: base_cfg.SdcppStartupRequestServiceSettings | None = None,
    ) -> tuple[list[str], dict[str, object]]:
        calls: list[tuple[list[str], dict[str, object]]] = []

        def launch_process(command: list[str], **kwargs: object) -> Any:
            calls.append((command, kwargs))
            return object()

        sdcpp.launch(port=port, extra_args=extra_args, service=service, launch_process_fn=launch_process)
        return calls[0]

    def test_sdcpp_backend_port_and_extra_args(self):
        cmd, kwargs = self._sdcpp_command(port=base_cfg.SDCPP_SERVICE.internal_port, extra_args=["--threads", "2"])
        self.assertEqual(cmd[0], str(sdcpp.build_dir() / "sd-server.exe"))
        self.assertEqual(cmd[cmd.index("--listen-port") + 1], str(base_cfg.SDCPP_SERVICE.internal_port))
        self.assertEqual(cmd[-2:], ["--threads", "2"])
        env = kwargs["env"]
        assert isinstance(env, dict)
        self.assertTrue(env["PATH"].startswith(str(sdcpp.build_dir())))

    def test_sdcpp_vulkan_selection_does_not_inject_rocm_runtime(self):
        command, kwargs = self._sdcpp_command(extra_args=["--build", "vulkan", "--threads", "2"])
        self.assertEqual(command[0], str(base_cfg.SDCPP_BUILDS["vulkan"] / "sd-server.exe"))
        self.assertNotIn("--build", command)
        self.assertEqual(command[-2:], ["--threads", "2"])
        env = kwargs["env"]
        assert isinstance(env, dict)
        self.assertTrue(env["PATH"].startswith(str(base_cfg.SDCPP_BUILDS["vulkan"])))

    def test_sdcpp_q4_profile_selects_actual_file_and_runtime_label(self):
        original = base_cfg.SDCPP_SERVICE.model
        service = replace(base_cfg.SDCPP_SERVICE)
        command, _ = self._sdcpp_command(extra_args=["--model-profile", "nova3d-q4"], service=service)
        self.assertNotIn("--model-profile", command)
        self.assertEqual(command[command.index("-m") + 1], base_cfg.SDCPP_MODELS["nova3d-q4"])
        self.assertEqual(service.model, "nova3d-q4")
        self.assertEqual(base_cfg.SDCPP_SERVICE.model, original)

    def test_audio_backend_port_and_default_model(self):
        calls: list[tuple[list[str], dict[str, object]]] = []

        def launch_process(command: list[str], **kwargs: object) -> object:
            calls.append((command, kwargs))
            return object()

        audiocpp.launch(
            port=speech_cfg.AUDIOCPP_SERVICE.internal_port,
            report_vram=False,
            launch_process_fn=launch_process,
            print_ready_fn=lambda *_args, **_kwargs: None,
        )
        cmd, kwargs = calls[0]
        self.assertEqual(cmd[cmd.index("--port") + 1], str(speech_cfg.AUDIOCPP_SERVICE.internal_port))
        self.assertEqual(cmd[cmd.index("--model-id") + 1], speech_cfg.AUDIOCPP_SERVICE.model)
        self.assertFalse(kwargs["report_vram"])

    def test_sdcpp_proxy_wiring(self):
        prepared: list[tuple[int, str]] = []
        backends: list[dict[str, object]] = []
        preloads: list[str] = []
        proxies: list[tuple[tuple[object, ...], dict[str, object]]] = []

        def prepare(port: int, title: str) -> None:
            prepared.append((port, title))

        def launch_backend(**kwargs: object) -> object:
            backends.append(kwargs)
            return SimpleNamespace(pid=123)

        def preload() -> None:
            preloads.append("called")

        def run_proxy(*args: object, **kwargs: object) -> None:
            proxies.append((args, kwargs))

        sdcpp_proxy.launch_proxy(
            extra_args=[], prepare_port=prepare, launch_backend=launch_backend, preload=preload, run_proxy=run_proxy
        )
        self.assertEqual(prepared, [(base_cfg.SDCPP_SERVICE.port, "SdCpp Proxy")])
        self.assertEqual(backends[0]["port"], base_cfg.SDCPP_SERVICE.internal_port)
        self.assertEqual(preloads, ["called"])
        proxy_args, proxy_kwargs = proxies[0]
        self.assertEqual(proxy_args[1], f"http://127.0.0.1:{base_cfg.SDCPP_SERVICE.internal_port}")
        self.assertIs(proxy_kwargs["on_response"], sdcpp.save_generated_images)

    def test_audio_proxy_wiring(self):
        prepared: list[tuple[int, str]] = []
        backends: list[dict[str, object]] = []
        snapshots: list[str] = []
        preloads: list[object] = []
        proxies: list[tuple[tuple[object, ...], dict[str, object]]] = []

        def prepare(port: int, title: str) -> None:
            prepared.append((port, title))

        def launch_backend(**kwargs: object) -> object:
            backends.append(kwargs)
            return SimpleNamespace(pid=123)

        def snapshot() -> object:
            snapshots.append("sampled")
            return object()

        def preload(on_success: object = None) -> None:
            preloads.append(on_success)

        def run_proxy(*args: object, **kwargs: object) -> None:
            proxies.append((args, kwargs))

        audiocpp_proxy.launch_proxy(
            extra_args=[],
            prepare_port=prepare,
            launch_backend=launch_backend,
            gpu_snapshot=snapshot,
            preload=preload,
            run_proxy=run_proxy,
        )
        self.assertEqual(prepared, [(speech_cfg.AUDIOCPP_SERVICE.port, "AudioCpp Proxy")])
        self.assertEqual(backends[0]["port"], speech_cfg.AUDIOCPP_SERVICE.internal_port)
        self.assertEqual(snapshots, ["sampled"])
        self.assertEqual(len(preloads), 1)
        proxy_args, proxy_kwargs = proxies[0]
        self.assertEqual(proxy_args[1], f"http://127.0.0.1:{speech_cfg.AUDIOCPP_SERVICE.internal_port}")
        self.assertIs(proxy_kwargs["transform"], audiocpp_proxy.transform)

    def test_llama_ini_overrides_and_alias(self):
        conf = llamacpp.LlamaConfig(ini_overrides={"ctx-size": "4096", "temperature": "0.25"})
        cmd = conf.build_cmd(llamacpp.DRY_RUN_LOG_FILE)
        self.assertEqual(cmd[cmd.index("--alias") + 1], conf.model.stem)
        self.assertEqual(cmd[cmd.index("--temperature") + 1], "0.25")
        self.assertEqual(cmd[cmd.index("--ctx-size") + 1], "4096")

    def test_pi_default_client_command(self):
        with CasePaths(__file__).temporary_directory() as folder:
            client = replace(coding_clients.PI_CLIENT, agent_dir=Path(folder) / "agent")
            launched: list[dict[str, object]] = []
            runs: list[tuple[list[str], dict[str, object]]] = []

            def launch_fn(**kwargs: object) -> None:
                launched.append(kwargs)

            def run_cmd(command: list[str], **kwargs: object) -> None:
                runs.append((command, kwargs))

            llamacpp_coding.main(argv=[], clients={"pi": client}, launch_fn=launch_fn, run_cmd=run_cmd)
            cmd, run_kwargs = runs[0]
            self.assertEqual(cmd[:2], [client.runtime_cmd, str(client.entry)])
            self.assertEqual(cmd[cmd.index("--model") + 1], llamacpp.LlamaConfig().alias)
            settings = json.loads((client.agent_dir / "settings.json").read_text(encoding="utf-8"))
            self.assertIn("+codemode", settings["defaultTools"])
            self.assertIn(client.packages[0].as_posix(), settings["packages"])
            self.assertEqual(run_kwargs["cwd"], project_cfg.BASE_DIR)
            env = run_kwargs["env"]
            assert isinstance(env, dict)
            self.assertEqual(env["PI_CODING_AGENT_DIR"], str(client.agent_dir))
            self.assertTrue(run_kwargs["check"])
            self.assertEqual(len(launched), 1)

    def test_kobold_native_config_and_cli_launch(self):
        """the chat stack asks for no transcription, so the built-in Whisper weight stays off."""
        original = speech_cfg.KOBOLDCPP_SERVICE.config.read_bytes()
        with CasePaths(__file__).temporary_directory() as folder:
            spawned: list[list[str]] = []

            def launch_process(command: list[str], **_kwargs: object) -> object:
                spawned.append(command)
                return object()

            _, config_path, _ = kobold.start_kobold(
                log_dir=Path(folder), generated_root=Path(folder) / "generated", launch_process_fn=launch_process
            )
            command = spawned[0]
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
        command = kobold.server_command(admin_password="local-secret")
        self.assertEqual(command[command.index("--adminpassword") + 1], "local-secret")
        command = kobold.server_command(admin_password="")
        self.assertNotIn("--adminpassword", command)

    def test_kobold_external_transcription_omits_whispermodel_flag(self):
        engines = (
            profile_cfg.AsrStartupEngine.AUDIOCPP,
            profile_cfg.AsrStartupEngine.NEMO,
            profile_cfg.AsrStartupEngine.WHISPER_VULKAN,
            profile_cfg.AsrStartupEngine.QWEN3_ASR,
            profile_cfg.AsrStartupEngine.PARAKEET_V3,
        )
        for engine in engines:
            service = replace(speech_cfg.KOBOLDCPP_SERVICE, transcription_engine=engine)
            with self.subTest(engine=engine):
                command = kobold.server_command(service=service)
                self.assertNotIn("--whispermodel", command)
                for index, token in enumerate(command):
                    if token.startswith("--") and index + 1 < len(command):
                        self.assertNotEqual(command[index + 1], "", f"{token} has an empty value")

    def test_kobold_without_a_transcription_engine_loads_no_whisper_model(self):
        service = replace(speech_cfg.KOBOLDCPP_SERVICE, transcription_engine=None)
        command = kobold.server_command(service=service)
        self.assertNotIn("--whispermodel", command)

    def test_kobold_opens_localhost_proxy_only_after_page_is_ready(self):
        probes: list[str] = []
        responses = iter([False, True, True])

        def probe(url: str, **_kwargs: object) -> bool:
            probes.append(url)
            return next(responses)

        opened: list[str] = []
        sleeps: list[float] = []
        kobold.open_streaming_ui(probe=probe, browser=opened.append, sleep_fn=sleeps.append)
        url = f"http://localhost:{speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_port}"
        backend_url = f"http://127.0.0.1:{speech_cfg.KOBOLDCPP_KCPPS_ARGS['port']}/"
        self.assertEqual(probes, [backend_url, backend_url, url])
        self.assertEqual(opened, [url])
        self.assertEqual(len(sleeps), 1)

    def test_kobold_without_proxy_preserves_native_browser_setting(self):
        service = replace(speech_cfg.KOBOLDCPP_SERVICE, streaming_ui=False)
        command = kobold.server_command(service=service)
        self.assertNotIn("--launch", command)
        self.assertNotIn("--cli", command)

    def test_kobold_main_does_not_remove_native_base_on_exit(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "base.kcpps"
            path.write_text("{}", encoding="utf-8")
            process = exited_process()
            service = replace(speech_cfg.KOBOLDCPP_SERVICE, streaming_ui=False)
            audio_service = replace(speech_cfg.AUDIOCPP_SERVICE, enabled=False)
            image_service = replace(base_cfg.SDCPP_SERVICE, enabled=False)
            started: list[tuple[object, object]] = []

            def start_kobold_fn(*args: object, **kwargs: object) -> tuple[object, Path, Path]:
                started.append((args, kwargs))
                return process, path, Path(folder) / "log"

            kobold.main(
                ["--model", "llamacpp/gemma-4-E4B-it-IQ4_XS"],
                service=service,
                audio_service=audio_service,
                image_service=image_service,
                start_kobold_fn=start_kobold_fn,
                print_summary_fn=lambda *_args, **_kwargs: None,
                sleep_fn=lambda _seconds: None,
            )
            command = kobold.server_command("shared", service=service, generated_root=Path(folder) / "generated")
            self.assertEqual(
                command[command.index("--model") + 1],
                str(project_cfg.LLMS_MULTILINGUAL_MODELS_DIR / "gemma-4-E4B-it-IQ4_XS.gguf"),
            )
            self.assertNotIn("--whispermodel", command)
            self.assertEqual(len(started), 1)
            self.assertEqual(path.read_text(encoding="utf-8"), "{}")

    def test_spawn_environment_and_extra_args(self):
        spawned: list[tuple[list[str], dict[str, object]]] = []

        def spawn(command: list[str], **kwargs: object) -> Any:
            spawned.append((command, kwargs))
            return running_process(pid=12345)

        with CasePaths(__file__).temporary_directory() as folder:
            launch_util.launch_module(
                "scripts.launchers.audiocpp.audiocpp_proxy",
                "test",
                mode=base_cfg.ConsoleTerminalLaunchMode.SPLIT_INDEPENDENT,
                extra_args=["--threads", "2"],
                hooks=launch_util.LaunchHooks(spawn=spawn, prune_temp=lambda: 0, temp_dir=Path(folder)),
            )
            cmd, kwargs = spawned[0]
            if platform_api.TARGET == "windows":
                self.assertTrue(cmd[-1].endswith("'--threads' '2'"))
            else:
                self.assertEqual(cmd[-2:], ["--threads", "2"])
            env = kwargs["env"]
            assert isinstance(env, dict)
            for name in ("TEMP", "TMP", "TMPDIR"):
                self.assertEqual(env[name], str(Path(folder)))

    def test_live_worker_uses_existing_launchers(self):
        original_mode = base_cfg.LAUNCH.console_terminal_mode
        original_argv = list(sys.argv)
        try:
            for name in ("sdcpp", "audiocpp", "llamacpp", "kobold"):
                with self.subTest(framework=name):
                    launched: list[str] = []

                    def fake_main(record: list[str] = launched) -> None:
                        record.append("called")

                    live_frameworks.launch_worker(name, launchers={name: fake_main})
                    self.assertEqual(launched, ["called"])
                    self.assertEqual(base_cfg.LAUNCH.console_terminal_mode, base_cfg.ConsoleTerminalLaunchMode.MERGE)
                    self.assertEqual(sys.argv[1:], ["--client", "none"] if name == "llamacpp" else [])
        finally:
            base_cfg.LAUNCH.console_terminal_mode = original_mode
            sys.argv = original_argv

    def test_merge_logging_launches_executable_directly(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "backend.log"
            process = running_process(pid=12345)
            spawned: list[tuple[list[str], dict[str, object]]] = []

            def spawn(command: list[str], **kwargs: object) -> Any:
                spawned.append((command, kwargs))
                return process

            assigned: list[int] = []
            launch_util.launch_process(
                ["backend.exe", "--config", "test.json"],
                "test",
                mode=base_cfg.ConsoleTerminalLaunchMode.MERGE,
                log_file=str(path),
                hooks=launch_util.LaunchHooks(
                    spawn=spawn, assign_job=assigned.append, prune_temp=lambda: 0, temp_dir=Path(folder)
                ),
            )
            command, kwargs = spawned[0]
            self.assertEqual(command, ["backend.exe", "--config", "test.json"])
            stdout: Any = kwargs["stdout"]
            self.assertEqual(stdout.name, str(path))
            self.assertIs(stdout, kwargs["stderr"])
            self.assertEqual(assigned, [12345])

    @unittest.skipUnless(platform_api.TARGET == "windows", "job-object lifecycle")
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
        def raise_error(error: Exception):
            def fetch(*_args: object, **_kwargs: object) -> requests.Response:
                raise error

            return fetch

        def fetch_status(status: int):
            def fetch(*_args: object, **_kwargs: object) -> requests.Response:
                return answer(status)

            return fetch

        for error in (requests.ConnectionError("refused"), requests.Timeout("slow")):
            getter = raise_error(error)
            with self.subTest(error=error):
                self.assertFalse(http_ready("http://backend/health", strict=True, get=getter))
        for status in (502, 503, 504):
            getter = fetch_status(status)
            with self.subTest(status=status):
                self.assertFalse(http_ready("http://backend/health", strict=True, get=getter))
        for status in (404, 500):
            getter = fetch_status(status)
            with self.subTest(status=status), self.assertRaises(requests.HTTPError):
                http_ready("http://backend/health", strict=True, get=getter)
        reachable = fetch_status(200)
        self.assertTrue(http_ready("http://backend/health", strict=True, get=reachable))

    def test_warmup_unexpected_errors_propagate(self):
        def fail(*_args: object, **_kwargs: object) -> requests.Response:
            raise ValueError("bad request")

        with self.assertRaisesRegex(ValueError, "bad request"):
            launch_util.trigger_preload(
                True, "test", "http://backend/speech", {}, background=False, hooks=launch_util.PreloadHooks(post=fail)
            )

    def test_warmup_waits_for_backend_then_posts_the_payload(self):
        ready_results = iter([False, True])
        ready_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
        seen: list[str] = []
        posted: list[tuple[str, dict[str, object]]] = []
        sleeps: list[float] = []

        def completed() -> None:
            seen.append("done")

        def ready(*args: object, **kwargs: object) -> bool:
            ready_calls.append((args, kwargs))
            return next(ready_results)

        def post(url: str, **kwargs: object) -> requests.Response:
            posted.append((url, kwargs))
            return answer(200)

        launch_util.trigger_preload(
            True,
            "test",
            "http://proxy/speech",
            {"text": "hi"},
            completed,
            background=False,
            ready_url="http://backend/health",
            hooks=launch_util.PreloadHooks(ready=ready, post=post, sleep=sleeps.append),
        )
        self.assertEqual(seen, ["done"])
        self.assertEqual(posted[0][0], "http://proxy/speech")
        self.assertEqual(posted[0][1]["json"], {"text": "hi"})
        self.assertEqual(len(ready_calls), 2)
        self.assertEqual(len(sleeps), 1)

    def test_pi_migration_preserves_local_changes(self):
        with CasePaths(__file__).temporary_directory() as folder:
            old, new = Path(folder) / "old", Path(folder) / "new"
            (old / "sessions").mkdir(parents=True)
            (old / "settings.json").write_text('{"theme":"dark"}', encoding="utf-8")
            (old / "sessions" / "history.jsonl").write_text("history", encoding="utf-8")
            client = replace(coding_clients.PI_CLIENT, agent_dir=new)
            supplied_env = {"PI_CODING_AGENT_DIR": str(old), "LITTLE_CODER_BASH_ALLOW": "custom-command"}
            env = llamacpp_coding.prepare_pi_env(client=client, env=supplied_env)
            self.assertIn("custom-command", env["LITTLE_CODER_BASH_ALLOW"])
            self.assertEqual((new / "sessions" / "history.jsonl").read_text(encoding="utf-8"), "history")
            (new / "settings.json").write_text('{"theme":"light"}', encoding="utf-8")
            llamacpp_coding.prepare_pi_env(client=client, env=supplied_env)
            self.assertEqual(json.loads((new / "settings.json").read_text(encoding="utf-8"))["theme"], "light")
            self.assertEqual(supplied_env["PI_CODING_AGENT_DIR"], str(old))
            for extension in client.extensions:
                self.assertEqual((new / "extensions" / extension.name).read_bytes(), extension.read_bytes())

    def test_health_polling_waits_for_real_success(self):
        probed: list[int] = []
        results = iter([False, False, True])

        def running(port: int) -> bool:
            probed.append(port)
            return next(results)

        self.assertTrue(
            launch_util.wait_for_backend(12345, 1, process=None, interval_s=0, running=running, sleep=lambda _s: None)
        )
        self.assertEqual(probed, [12345, 12345, 12345])
        self.assertFalse(
            launch_util.wait_for_backend(12345, 0, process=None, running=lambda _port: False, sleep=lambda _s: None)
        )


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

    def test_skipped_lines_name_each_skipped_test_category_and_reason(self):
        outcomes = [
            ("passed", "a", ""),
            ("skipped", "scripts/tests/cases/shared/models/test_x.py::Case::test_x", "Skipped: reason here"),
            ("skipped", "scripts/tests/cases/suites/frameworks_smoke.py::Case::test_y", "Skipped: other reason"),
        ]
        self.assertEqual(
            skipped_lines(outcomes),
            [
                "[SUITE] skipped shared scripts/tests/cases/shared/models/test_x.py::Case::test_x: reason here",
                "[SUITE] skipped suites scripts/tests/cases/suites/frameworks_smoke.py::Case::test_y: other reason",
            ],
        )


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

    guard the tests themselves against accidental
    process/port side effects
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

    one file states the outcome, so nobody has to re-run the
    suite to read a count that scrolled past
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
            launch_util._forbid_process_actions(),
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
    for line in skipped_lines(runner.outcomes):
        print(line)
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
    print("[NEXT] run bat/windows/checks/test_live_launchers.bat or test_live_backends.bat")
    return 0


if __name__ == "__main__":
    with timed("shared/frameworks_smoke"):
        raise SystemExit(main())
