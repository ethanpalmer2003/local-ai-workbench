"""Launch-command regressions for the default model-free framework smoke suite."""

import contextlib
import json
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from src.config import launcher_base as base_cfg
from src.config import launcher_profiles as profile_cfg
from src.config import launcher_speech as speech_cfg
from src.config import project_config as project_cfg
from src.config.coding_agent import clients as coding_clients
from src.launchers import launch_util
from src.launchers.koboldcpp import kobold
from src.launchers.llamacpp import llamacpp, llamacpp_coding
from src.launchers.sdcpp import proxy as sdcpp_proxy
from src.launchers.sdcpp import server as sdcpp
from src.launchers.speech.both.audiocpp import audiocpp, audiocpp_proxy
from src.shared.platform import api as platform_api
from src.tests.cases.suites import live_frameworks
from src.tests.shared.model_free import fixture_processes
from src.tests.shared.paths import CasePaths
from src.tests.shared.process_fixtures import exited_process, running_process


class _ProxyRecorders:
    def __init__(self) -> None:
        self.prepared: list[tuple[int, str]] = []
        self.backends: list[dict[str, object]] = []
        self.preloads: list[str] = []
        self.proxies: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def prepare(self, port: int, title: str) -> None:
        self.prepared.append((port, title))

    def launch_backend(self, **kwargs: object) -> object:
        self.backends.append(kwargs)
        return SimpleNamespace(pid=123)

    def preload(self, on_success: object = None) -> None:
        self.preloads.append("called")

    def run_proxy(self, *args: object, **kwargs: object) -> None:
        self.proxies.append((args, kwargs))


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
            self.assertIn("src.launchers.llamacpp.llamacpp_terminal", cmd)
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
        self.assertEqual(cmd[0], str(sdcpp.build_dir() / f"sd-server{platform_api.EXECUTABLE_SUFFIX}"))
        self.assertEqual(cmd[cmd.index("--listen-port") + 1], str(base_cfg.SDCPP_SERVICE.internal_port))
        self.assertEqual(cmd[-2:], ["--threads", "2"])
        env = kwargs["env"]
        assert isinstance(env, dict)
        self.assertTrue(env["PATH"].startswith(str(sdcpp.build_dir())))

    def test_sdcpp_vulkan_selection_does_not_inject_rocm_runtime(self):
        command, kwargs = self._sdcpp_command(extra_args=["--build", "vulkan", "--threads", "2"])
        self.assertEqual(
            command[0], str(base_cfg.SDCPP_BUILDS["vulkan"] / f"sd-server{platform_api.EXECUTABLE_SUFFIX}")
        )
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

    def test_sdcpp_flux3_and_qwen_profiles_load_separate_components(self):
        for profile in (
            "flux3-klein-q4",
            "qwen-image-2-1-turbo-q4",
            "z-image-turbo-q4",
            "anima-turbo-q4",
            "ming-image-02-q4",
        ):
            with self.subTest(profile=profile):
                command, _ = self._sdcpp_command(
                    extra_args=["--model-profile", profile], service=replace(base_cfg.SDCPP_SERVICE)
                )
                args = base_cfg.SDCPP_MODEL_ARGS[profile]
                self.assertNotIn("-m", command)
                self.assertEqual(command[command.index("--diffusion-model") + 1], args["diffusion-model"])
                self.assertEqual(command[command.index("--llm") + 1], args["llm"])
                self.assertEqual(command[command.index("--vae") + 1], args["vae"])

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
        self.assertEqual(project_cfg.AUDIOCPP_BIN_DIR, project_cfg.AUDIOCPP_VULKAN_BIN_DIR)
        server = json.loads(Path(base_cfg.AUDIOCPP_SERVER_ARGS["config"]).read_text(encoding="utf-8"))
        self.assertEqual(server["backend"], "vulkan")
        self.assertEqual(cmd[cmd.index("--port") + 1], str(speech_cfg.AUDIOCPP_SERVICE.internal_port))
        self.assertEqual(cmd[cmd.index("--model-id") + 1], speech_cfg.AUDIOCPP_SERVICE.model)
        self.assertFalse(kwargs["report_vram"])

    def test_sdcpp_proxy_wiring_starts_lazily(self):
        recorders = _ProxyRecorders()
        sdcpp_proxy.launch_proxy(
            extra_args=[],
            prepare_port=recorders.prepare,
            launch_backend=recorders.launch_backend,
            run_proxy=recorders.run_proxy,
        )
        self.assertEqual(recorders.prepared, [(base_cfg.SDCPP_SERVICE.port, "SdCpp Proxy")])
        self.assertEqual(recorders.backends, [])
        self.assertEqual(recorders.preloads, [])
        proxy_args, proxy_kwargs = recorders.proxies[0]
        self.assertEqual(proxy_args[1], f"http://127.0.0.1:{base_cfg.SDCPP_SERVICE.internal_port}")
        self.assertIs(proxy_kwargs["on_response"], sdcpp.save_generated_images)
        self.assertIsNotNone(proxy_kwargs.get("lazy_backend"))

    def test_audio_proxy_wiring_starts_lazily(self):
        recorders = _ProxyRecorders()
        snapshots: list[str] = []

        def snapshot() -> object:
            snapshots.append("sampled")
            return object()

        audiocpp_proxy._launch_proxy(
            extra_args=[],
            prepare_port=recorders.prepare,
            launch_backend=recorders.launch_backend,
            gpu_snapshot=snapshot,
            run_proxy=recorders.run_proxy,
        )
        self.assertEqual(recorders.prepared, [(speech_cfg.AUDIOCPP_SERVICE.port, "AudioCpp Proxy")])
        self.assertEqual(recorders.backends, [])
        self.assertEqual(snapshots, [])
        self.assertEqual(recorders.preloads, [])
        proxy_args, proxy_kwargs = recorders.proxies[0]
        self.assertEqual(proxy_args[1], f"http://127.0.0.1:{speech_cfg.AUDIOCPP_SERVICE.internal_port}")
        self.assertIs(proxy_kwargs["transform"], audiocpp_proxy.transform)
        self.assertIsNotNone(proxy_kwargs.get("lazy_backend"))

    def test_llama_ini_overrides_and_alias(self):
        conf = llamacpp.LlamaConfig(ini_overrides={"ctx-size": "4096", "temperature": "0.25"})
        cmd = conf.build_cmd(llamacpp.DRY_RUN_LOG_FILE)
        self.assertEqual(cmd[cmd.index("--alias") + 1], conf.model.stem)
        self.assertEqual(cmd[cmd.index("--temperature") + 1], "0.25")
        self.assertEqual(cmd[cmd.index("--ctx-size") + 1], "4096")

    def test_oppi_default_client_command(self):
        with CasePaths(__file__).temporary_directory() as folder:
            client = replace(coding_clients.OPPI_CLIENT, agent_dir=Path(folder) / "agent")
            proxy_args: list[object] = []
            runs: list[tuple[list[str], dict[str, object]]] = []

            def start_proxy(args: object) -> None:
                proxy_args.append(args)

            def run_cmd(command: list[str], **kwargs: object) -> None:
                runs.append((command, kwargs))

            with (
                mock.patch("src.launchers.llamacpp.llamacpp_proxy.running", side_effect=[False, True]),
                mock.patch("src.launchers.llamacpp.llamacpp_proxy.start", side_effect=start_proxy),
            ):
                llamacpp_coding.main(argv=[], clients={"oppi": client}, run_cmd=run_cmd)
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
            self.assertEqual(len(proxy_args), 1)

    def test_kobold_native_config_and_cli_launch(self):
        """the chat stack asks for no transcription, so the built-in Whisper weight stays off."""
        original = speech_cfg.KOBOLDCPP_SERVICE.config.read_bytes()
        with CasePaths(__file__).temporary_directory() as folder:
            spawned: list[list[str]] = []

            def launch_process(command: list[str], **_kwargs: object) -> object:
                spawned.append(command)
                return object()

            _, config_path, _ = kobold._start_kobold(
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
            profile_cfg.AsrStartupEngine.WHISPER_VULKAN,
            profile_cfg.AsrStartupEngine.QWEN3_ASR,
            profile_cfg.AsrStartupEngine.PARAKEET_V3,
            profile_cfg.AsrStartupEngine.PARAKEET_FLUID,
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
        kobold._open_streaming_ui(probe=probe, browser=opened.append, sleep_fn=sleeps.append)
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
                ["--model", "llm/multilingual_models/gemma-4-E4B-it-IQ4_XS.gguf"],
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
                "src.launchers.speech.both.audiocpp.audiocpp_proxy",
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
            "import os, subprocess, sys; from src.launchers import launch_util; "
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
