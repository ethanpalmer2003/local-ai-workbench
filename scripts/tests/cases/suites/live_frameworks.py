"""Live workflow generation checks and ownership of start/stop workers.

One target per user-facing launch entry. Backend probes cover engines/models
  that launchers do not exercise. The two sets must stay disjoint.

the processes a launcher target may need in its own console. `dsh` is the desktop client the
  headless target drives, and `practice` runs in this process instead of spawning a worker
the installed tree each target launches from, so a moved build marks the row stale
"""

import argparse
import base64
import contextlib
import io
import json
import os
import subprocess
import sys
import threading
import time
import unittest
import wave
from collections.abc import Callable, Generator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from scripts.benchmarks.shared import provenance
from scripts.benchmarks.shared.reporting import RunReport
from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.shared import live_stamp, stage_times
from scripts.config.shared.test_plans import LAUNCHER_TARGETS as TEST_LAUNCHER_TARGETS
from scripts.launchers import launch_util
from scripts.launchers.koboldcpp import kobold, kobold_lite
from scripts.launchers.llamacpp import llamacpp, llamacpp_coding
from scripts.launchers.sdcpp import proxy as sdcpp_proxy
from scripts.launchers.sdcpp import server as sdcpp
from scripts.launchers.speech.both.audiocpp import audiocpp, audiocpp_proxy
from scripts.shared import consent, processes
from scripts.shared.execution_context import require_native_execution
from scripts.shared.http_server import request
from scripts.shared.platform import api as platform_api
from scripts.shared.wait import wait_ready
from scripts.tests.shared.paths import CasePaths, RunPaths
from scripts.tests.shared.progress import ProgressBar
from scripts.tests.shared.timing import TimedTextTestResult

type Listener = Callable[[set[str]], list[tuple[str, Any]]]

live_timeout = 300.0
LAUNCHER_TARGETS: tuple[str, ...] = TEST_LAUNCHER_TARGETS
WORKER_TARGETS: tuple[str, ...] = ("sdcpp", "audiocpp", "llamacpp", "kobold")
TARGET_COMPONENTS: dict[str, str] = {
    "sdcpp": "sdcpp",
    "audiocpp": "audiocpp",
    "llamacpp": "llamacpp",
    "kobold": "koboldcpp",
    "practice": "audiocpp",
}


def audiocpp_payload() -> dict[str, object]:
    """The proxy defaults to streaming when stream is absent. RIFF requires false."""
    return {
        "input": "This is a short framework test.",
        "voice": speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value,
        "model": speech_cfg.AUDIOCPP_SERVICE.model,
        "response_format": "wav",
        "stream": False,
    }


class LiveFrameworks(unittest.TestCase):
    def test_sdcpp(self):
        url = f"http://127.0.0.1:{base_cfg.SDCPP_SERVICE.port}"
        status, body, _ = request(
            url + "/v1/images/generations",
            {
                "prompt": "a red cube on a white background",
                "width": 256,
                "height": 256,
                "steps": 1,
                "seed": 1,
                "response_format": "b64_json",
                "_skip_save": True,
            },
            timeout=live_timeout,
        )
        self.assertEqual(status, 200, body[:1000])
        image = base64.b64decode(json.loads(body)["data"][0]["b64_json"], validate=True)
        from PIL import Image

        with Image.open(io.BytesIO(image)) as generated:
            self.assertEqual(generated.size, (256, 256))
            generated.verify()

    def test_audiocpp(self):
        url = f"http://127.0.0.1:{speech_cfg.AUDIOCPP_SERVICE.port}"
        status, body, _ = request(url + "/v1/audio/speech", audiocpp_payload(), timeout=live_timeout)
        self.assertEqual(status, 200, body[:1000])
        self.assertEqual(body[:4], b"RIFF", body[:200])
        with wave.open(io.BytesIO(body), "rb") as wav:
            self.assertGreater(wav.getnframes(), 0)
            pcm = wav.readframes(wav.getnframes())
            self.assertEqual(wav.getsampwidth(), 2)
            self.assertTrue(any(pcm), "generated audio is entirely silent")

    def test_llamacpp(self):
        """Pi is the coding client this repository starts, tests and updates. The rest are parked."""
        status, body, _ = request(base_cfg.llama_base_url() + "/models", timeout=10)
        self.assertEqual(status, 200, body[:1000])
        self.assertIn(llamacpp.LlamaConfig().alias, [entry["id"] for entry in json.loads(body)["data"]])
        env = llamacpp_coding.prepare_pi_env(coding_clients.PI_CLIENT)
        self.check_coding_client(coding_clients.PI_CLIENT, llamacpp_coding.pi_command(llamacpp.LlamaConfig()), env)

    def check_coding_client(
        self, client: coding_clients.SharedStartupRequestCodingClientSettings, cmd: list[str], env: dict[str, str]
    ):
        sessions = client.agent_dir / "sessions"
        previous_sessions = set(sessions.rglob("*.jsonl"))
        cmd = [
            *cmd,
            "--mode",
            "json",
            "-p",
            "--no-tools",
            "Reply with exactly FRAMEWORK_TEST_OK. Do not call any tools.",
        ]
        result = subprocess.run(
            cmd,
            cwd=project_cfg.SCRIPTS_DIR,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=live_timeout,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        self.assertNotIn("EPERM", result.stderr + result.stdout)
        self.assertTrue(set(sessions.rglob("*.jsonl")) - previous_sessions, "Pi did not persist its session")
        messages = []
        for line in result.stdout.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "message_end" and event.get("message", {}).get("role") == "assistant":
                messages.append(event["message"])
        self.assertTrue(messages, "Pi did not emit a completed assistant message")
        text = "".join(block.get("text", "") for block in messages[-1]["content"] if block.get("type") == "text")
        self.assertIn("FRAMEWORK_TEST_OK", text)
        self.assertNotEqual(messages[-1].get("stopReason"), "error")

    def test_kobold(self):
        url = f"http://127.0.0.1:{speech_cfg.KOBOLDCPP_KCPPS_ARGS['port']}"
        status, body, _ = request(
            url + "/api/v1/generate",
            {"prompt": "A short greeting: Hello", "max_length": 16, "temperature": 0.1},
            timeout=live_timeout,
        )
        self.assertEqual(status, 200, body[:1000])
        self.assertTrue(json.loads(body)["results"][0]["text"].strip(), "Kobold returned no generated text")

    def test_kobold_lite_patches_the_installed_page(self):
        """the page ships inside the exe, so only a live fetch proves its anchors survived an update.

        and the proxy must serve the patched page, not
        the raw one, on its own port
        """
        backend = f"http://127.0.0.1:{kobold_port()}/"
        status, body, _ = request(backend, timeout=live_timeout)
        self.assertEqual(status, 200, body[:1000])
        for variant in ("local", "pr"):
            patched = kobold_lite.patch_lite(body.decode("utf-8"), variant)
            marker = "window.koboldAudioStream" if variant == "local" else "tts_stream_audio"
            self.assertIn(marker, patched)
        lite = f"http://127.0.0.1:{speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_port}/"
        status, served, _ = request(lite, timeout=30)
        self.assertEqual(status, 200, served[:500])
        self.assertIn("window.koboldAudioStream", served, "the Lite proxy served an unpatched page")

    def test_combined_proxies(self):
        """Readiness only. Standalone AudioCpp/sd.cpp targets own generation."""
        targets = []
        for service, path in ((speech_cfg.AUDIOCPP_SERVICE, "/health"), (base_cfg.SDCPP_SERVICE, "/v1/models")):
            if service.enabled and service.mode == base_cfg.ServiceMode.PROXY:
                targets.append((service.port, path))
        self.assertTrue(targets, "Kobold combined launch started no proxies")
        for port, path in targets:
            status, body, _ = request(f"http://127.0.0.1:{port}{path}", timeout=10)
            self.assertEqual(status, 200, body[:500])


def kobold_port() -> int:
    value = speech_cfg.KOBOLDCPP_KCPPS_ARGS["port"]
    if not isinstance(value, int):
        raise TypeError("Kobold port must be an integer")
    return value


def workflow_ports(framework: str) -> list[int]:
    if framework == "llamacpp":
        return [base_cfg.LLAMACPP_SERVICE.port] + (
            [base_cfg.LLAMACPP_SERVICE.internal_port]
            if base_cfg.LLAMACPP_SERVICE.mode == base_cfg.ServiceMode.PROXY
            else []
        )
    if framework == "kobold":
        ports = [kobold_port()]
        for service in (speech_cfg.AUDIOCPP_SERVICE, base_cfg.SDCPP_SERVICE):
            if service.enabled and service.mode == base_cfg.ServiceMode.PROXY:
                ports.extend((service.port, service.internal_port))
        return ports
    service = base_cfg.SDCPP_SERVICE if framework == "sdcpp" else speech_cfg.AUDIOCPP_SERVICE
    return [service.port, service.internal_port]


def launch_worker(
    framework: str, ini_set: list[str] | None = None, *, launchers: Mapping[str, Callable[[], None]] | None = None
) -> None:
    """use existing launchers for ports, commands, config, warmup and proxy wiring."""
    base_cfg.LAUNCH.console_terminal_mode = base_cfg.ConsoleTerminalLaunchMode.MERGE
    sys.argv = ["framework-test-worker", *(["--client", "none"] if framework == "llamacpp" else [])]
    for setting in ini_set or []:
        sys.argv.extend(["--ini-set", setting])
    defaults: dict[str, Callable[[], None]] = {
        "sdcpp": sdcpp_proxy.main,
        "audiocpp": audiocpp_proxy.main,
        "llamacpp": llamacpp_coding.main,
        "kobold": kobold.main,
    }
    targets = defaults if launchers is None else launchers
    targets[framework]()


def worker_main(framework: str, ini_set: list[str] | None = None) -> int:
    """the worker covers the existing kill-on-close job before creating any descendants.

    --client none returns with llama-server running.
    Retain the worker's job handle
    """
    launch_util.assign_process_to_job(os.getpid())
    processes: list[subprocess.Popen[Any]] = []
    stopping = threading.Event()

    def stop_backends(code: int) -> None:
        stopping.set()
        for process in processes:
            if process.poll() is None:
                launch_util.kill_process_tree(process.pid)
        os._exit(code)

    def watch_process(process: subprocess.Popen[Any]) -> None:
        processes.append(process)

        def backend_exited() -> None:
            code = process.wait()
            if stopping.is_set():
                return
            print(f"[FAIL] backend pid {process.pid} exited with {code}", file=sys.stderr, flush=True)
            stop_backends(1)

        threading.Thread(target=backend_exited, daemon=True).start()

    def observed_launch(*args: Any, **kwargs: Any) -> subprocess.Popen[Any]:
        process = launch_util.launch_process(*args, **kwargs)
        watch_process(process)
        return process

    sdcpp.launch_process = observed_launch
    audiocpp.launch_process = observed_launch
    llamacpp.launch_process = observed_launch
    kobold.launch_process = observed_launch

    launch_worker(framework, ini_set)
    if framework == "llamacpp":
        threading.Event().wait()
    return 1


def _require_free_ports(framework: str, ports: list[int], *, listening: Listener | None = None) -> set[str]:
    listener = processes._listening_pids if listening is None else listening
    old_pids = {pid for _, pid in listener({str(port) for port in ports})}
    if old_pids:
        raise RuntimeError(f"Existing {framework} ports are occupied; sessions retained: {sorted(old_pids)}")
    if framework == "llamacpp" and launch_util.llama_server_running():
        raise RuntimeError("Existing llama.cpp session retained; isolated workflow check requires free runtimes")
    return old_pids


def _worker_env(output: RunPaths) -> dict[str, str]:
    """the agent host's PYTHONHOME must not redirect packaged Python backends."""
    env = dict(os.environ)
    env.pop("PYTHONHOME", None)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env["AI_LOGS_DIR"] = str(output.logs)
    env["AI_OUTPUT_DIR"] = str(output.artifacts)
    return env


def _worker_command(framework: str, ini_overrides: dict[str, str] | None) -> list[str]:
    overrides = [
        argument for key, value in (ini_overrides or {}).items() for argument in ("--ini-set", f"{key}={value}")
    ]
    return [sys.executable, "-m", "scripts.tests.cases.suites.frameworks_smoke", "--worker", framework, *overrides]


def _ready_url(framework: str, ports: list[int]) -> str:
    if framework == "kobold":
        return f"http://127.0.0.1:{kobold_port()}/api/v1/model"
    if framework == "sdcpp":
        return f"http://127.0.0.1:{ports[0]}/v1/models"
    return f"http://127.0.0.1:{ports[0]}/health"


def _ports_ready(ports: list[int], old_pids: set[str], ready_url: str, *, listening: Listener | None = None) -> bool:
    listener = processes._listening_pids if listening is None else listening
    try:
        listeners = listener({str(port) for port in ports})
        new_ports = {int(port) for port, pid in listeners if pid not in old_pids}
        return set(ports).issubset(new_ports) and request(ready_url, timeout=2)[0] == 200
    except (requests.RequestException, ConnectionError):
        return False


def _await_ready(
    worker: subprocess.Popen[Any],
    framework: str,
    ports: list[int],
    old_pids: set[str],
    ready_url: str,
    log_path: Path,
    *,
    listening: Listener | None = None,
) -> None:
    wait_ready(
        lambda: _ports_ready(ports, old_pids, ready_url, listening=listening),
        live_timeout,
        label=f"{framework} (log: {log_path})",
        process=worker,
        interval=0.5,
    )


def _stop_worker(
    worker: subprocess.Popen[Any],
    framework: str,
    ports: list[int],
    log_path: Path,
    *,
    kill: Callable[[int], Any] | None = None,
    listening: Listener | None = None,
) -> None:
    """A forced tree kill also covers packaged executables that escape job inheritance."""
    killer = launch_util.kill_process_tree if kill is None else kill
    listener = processes._listening_pids if listening is None else listening
    if worker.poll() is None:
        killer(worker.pid)
    if worker.stdin is not None:
        worker.stdin.close()
    try:
        worker.wait(timeout=10)
    except subprocess.TimeoutExpired:
        killer(worker.pid)
        worker.wait(timeout=10)
    targets = {str(port) for port in ports}
    deadline = time.monotonic() + 10
    while listener(targets) and time.monotonic() < deadline:
        time.sleep(0.25)
    if listener(targets):
        raise RuntimeError(f"{framework} shutdown left occupied ports {ports}; see {log_path}")
    print(f"[STOPPED] {framework}: ports released", flush=True)


@dataclass(frozen=True)
class FrameworkSeams:
    listening: Listener | None = None
    spawn: Callable[..., Any] | None = None
    kill: Callable[[int], Any] | None = None


@contextlib.contextmanager
def running_framework(
    framework: str,
    output: RunPaths | None = None,
    ini_overrides: dict[str, str] | None = None,
    *,
    seams: FrameworkSeams | None = None,
) -> Generator[Path]:
    active = FrameworkSeams() if seams is None else seams
    spawn = subprocess.Popen if active.spawn is None else active.spawn
    if platform_api.TARGET != "windows":
        raise RuntimeError("live start/stop tests require Windows")
    ports = workflow_ports(framework)
    old_pids = _require_free_ports(framework, ports, listening=active.listening)
    output = output or CasePaths(__file__).new_run()
    log_path = output.logs / f"{framework}_{time.time_ns()}.log"
    with log_path.open("wb") as log:
        worker = spawn(
            _worker_command(framework, ini_overrides),
            cwd=project_cfg.BASE_DIR,
            env=_worker_env(output),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            **platform_api.hidden_process_options(),
        )
        try:
            launch_util.assign_process_to_job(worker.pid)
            print(f"[START] {framework}: reserved free ports {ports}; log: {log_path}", flush=True)
            _await_ready(
                worker, framework, ports, old_pids, _ready_url(framework, ports), log_path, listening=active.listening
            )
            print(f"[READY] {framework}", flush=True)
            yield log_path
        finally:
            _stop_worker(worker, framework, ports, log_path, kill=active.kill, listening=active.listening)


def run_live(frameworks: list[str]) -> bool:
    if live_stamp._unchanged("launchers", frameworks):
        print(
            f"[SKIP] launchers: sources unchanged since the last pass ({', '.join(frameworks)}); "
            "set AI_LIVE_FORCE=1 to rerun",
            flush=True,
        )
        return True
    context = dict(require_native_execution("Native framework workflows"))
    from scripts.tests.shared.native_suites import native_policy, refuse_existing_sessions

    with native_policy():
        launch_util.assign_current_process_to_job()
        refuse_existing_sessions()
        passed = _run_live(frameworks, context)
    if passed:
        live_stamp._record("launchers", frameworks)
    return passed


def run_practice(output: RunPaths) -> tuple[bool, Path]:
    """Language/test stack through the saved-PCM gateway (llama.cpp runtime)."""
    log_path = output.logs / f"practice_{time.time_ns()}.log"
    command = [sys.executable, "-m", "scripts.tests.cases.probes.asr.practice_smoke", "--runtimes", "llamacpp"]
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            command,
            cwd=project_cfg.BASE_DIR,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        launch_util.assign_process_to_job(process.pid)
        try:
            code = process.wait(timeout=600)
        except subprocess.TimeoutExpired:
            launch_util.kill_process_tree(process.pid)
            process.wait(timeout=15)
            return False, log_path
    return code == 0, log_path


def _run_live(frameworks: list[str], context: dict[str, Any]) -> bool:
    output = CasePaths(__file__).new_run()
    report = RunReport("native/launchers", "native-launchers")
    report.settings["execution_context"] = context
    report.record_provenance(
        models=[],
        frameworks=[
            provenance.framework_state(TARGET_COMPONENTS[name]) for name in frameworks if name in TARGET_COMPONENTS
        ],
    )
    report.save(output)
    rows: list[dict[str, Any]] = []
    progress = ProgressBar(len(frameworks), "launchers")
    console_title = os.environ.get("AI_TEST_TITLE", "Live Launchers")
    launch_util._set_console_title(console_title)
    passed = True
    for name in frameworks:
        started = time.perf_counter()
        progress.update(name)
        row: dict[str, Any] = {"target": name, "kind": "launcher", "status": "running"}
        try:
            if name == "practice":
                ok, log_path = run_practice(output)
                row.update(status="completed" if ok else "failed", log=str(log_path))
            else:
                with running_framework(name, output) as log_path:
                    method = f"test_{name}"
                    suite = unittest.TestSuite([LiveFrameworks(method)])
                    if name == "kobold":
                        suite.addTest(LiveFrameworks("test_combined_proxies"))
                    result = unittest.TextTestRunner(verbosity=2, resultclass=TimedTextTestResult).run(suite)
                    row["tests"] = getattr(result, "case_seconds", {})
                    row.update(status="completed" if result.wasSuccessful() else "failed", log=str(log_path))
            passed = row["status"] != "failed" and passed
        except Exception as error:
            print(f"[FAIL] {name}: {error}", file=sys.stderr)
            row.update(status="failed", reason=str(error))
            passed = False
        row["seconds"] = round(time.perf_counter() - started, 3)
        rows.append(row)
        report.results = rows
        report.status = "completed" if passed else "failed"
        report.save(output)
        print(f"[TIME] {name}: {row['seconds']:.3f}s", flush=True)
        launch_util._set_console_title(console_title)
    report.status = "completed" if passed else "failed"
    report.results = rows
    report.save(output)
    launch_util._set_console_title(console_title)
    print(f"[RESULTS] {output.artifacts}")
    return passed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", choices=(*LAUNCHER_TARGETS, "all"), default=list(LAUNCHER_TARGETS))
    parser.add_argument("--timeout", type=float, default=180)
    consent.flag(parser)
    args = parser.parse_args()
    if not consent.ask("Live framework suites", stage_times.typical("launchers"), args.yes):
        return 1
    global live_timeout
    live_timeout = args.timeout
    targets: list[str] = (
        list(LAUNCHER_TARGETS) if "all" in args.only else [str(name) for name in args.only if name != "all"]
    )
    return 0 if run_live(targets) else 1


if __name__ == "__main__":
    raise SystemExit(main())
