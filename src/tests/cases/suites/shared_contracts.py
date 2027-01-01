"""Shared download, startup, and memory contracts. No downloads or model launches."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest import mock

from src.config import launcher_base as base_cfg
from src.config import project_config as project_cfg
from src.download.models import cli_download
from src.launchers import polystrata_lazy, polystrata_proxy, proxy_util
from src.launchers.llamacpp import llamacpp, llamacpp_proxy
from src.launchers.runtime import gpu_memory
from src.launchers.shared.services.vram_estimate import _kv_cache_mib
from src.review.audit.inventory_code import _inspect_source
from src.shared.timing import timed
from src.tests.shared.model_free import fixture_processes
from src.tests.shared.paths import CasePaths
from src.tests.shared.workbook_fixtures import FakeWorkbook, FakeWorksheet, WorkbookLoader
from src.tools.input import split_from_csv, voice_model, voice_workflow


class _FakeLlamaProcess:
    pid = 1234

    def poll(self):
        return None


def _llama_launch_recorder(started: list[object]) -> Any:
    def launch(*, conf: Any, mode: object) -> _FakeLlamaProcess:
        started.append(conf)
        return _FakeLlamaProcess()

    return launch


class _AliveFakeProcess:
    pid = 4321

    def __init__(self) -> None:
        self.alive = True

    def poll(self):
        return None if self.alive else 1

    def kill(self) -> None:
        self.alive = False

    def wait(self, timeout: float | None = None) -> int:
        return 0


class SharedContracts(unittest.TestCase):
    def test_structure_audit_counts_elif_and_nested_functions_correctly(self):
        source = '''def example(value):
    """Not code.
    Still not code.
    """
    # Not code either.
    if value:
        return 1
    elif not value:
        return 2
    def nested():
        for item in value:
            if item:
                return item
    return nested()
'''
        outer, inner = _inspect_source(source, "example.py")
        self.assertEqual((outer.code_lines, outer.depth), (7, 1))
        self.assertEqual((inner.code_lines, inner.depth), (4, 2))

    def test_structure_audit_measures_nested_control_flow(self):
        source = "def deep():\n    for a in []:\n        if a:\n            while a:\n                with a:\n                    pass\n"
        self.assertEqual(_inspect_source(source, "deep.py")[0].depth, 4)

    def test_structure_audit_measures_factory_methods_separately(self):
        source = (
            "def factory():\n    class Handler:\n        def handle(self):\n            for item in []:\n      "
            "          pass\n    return Handler\n"
        )
        factory, method = _inspect_source(source, "factory.py")
        self.assertEqual((factory.code_lines, factory.depth), (3, 0))
        self.assertEqual((method.code_lines, method.depth), (3, 1))

    def test_xlsx_transcripts_preserve_existing_entries_across_sheets(self):
        workbook = FakeWorkbook(
            [
                FakeWorksheet([("first", "new first"), ("second", "new second")]),
                FakeWorksheet([(None, "third", "new third"), ("third", "do not overwrite")]),
            ]
        )
        loader = WorkbookLoader(workbook)
        mapping = {"first": "existing"}
        files = [Path(name + ".wav") for name in ("first", "second", "third")]
        self.assertEqual(
            voice_workflow._import_xlsx_transcripts(Path("transcripts.xlsx"), files, mapping, loader=loader), 2
        )
        self.assertEqual(mapping, {"first": "existing", "second": "new second", "third": "new third"})
        self.assertEqual(loader.calls, [(Path("transcripts.xlsx"), True)])
        self.assertTrue(workbook.closed)

    def test_voice_download_records_the_build_and_digest_once(self):
        url = "https://example.test/clips.zip?updated=1755551893"
        with tempfile.TemporaryDirectory() as tmp:
            workspace = voice_model.VoiceWorkspace(Path(tmp), "voice")
            workspace.generated.mkdir(parents=True)
            workspace.archive.write_bytes(b"clips")
            config = voice_model.VoiceConfig(url=url)
            self.assertTrue(voice_model.record_source(config, workspace))
            self.assertEqual(
                json.loads(workspace.source_manifest.read_text(encoding="utf-8")),
                {"url": url, "build": "1755551893", "sha256": hashlib.sha256(b"clips").hexdigest(), "bytes": 5},
            )
            self.assertFalse(voice_model.record_source(config, workspace))

    def test_voice_source_manifest_needs_a_fetched_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = voice_model.VoiceWorkspace(Path(tmp), "manual")
            manual = voice_model.VoiceConfig(url=None)
            fetched = voice_model.VoiceConfig(url="https://example.test/clips.zip")
            self.assertFalse(voice_model.record_source(manual, workspace))
            self.assertFalse(voice_model.record_source(fetched, workspace))
            self.assertFalse(workspace.source_manifest.exists())

    def test_voice_download_discards_the_archive_after_extracting(self):
        def fetch(_url, destination):
            destination.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(destination, "w") as archive:
                archive.writestr("clip.wav", b"RIFF")

        with tempfile.TemporaryDirectory() as tmp:
            workspace = voice_model.VoiceWorkspace(Path(tmp), "voice")
            config = voice_model.VoiceConfig(url="https://example.test/clips.zip?updated=1755551893")
            voice_workflow._ensure_sources(config, workspace, fetch=fetch)
            self.assertTrue((workspace.directory / "voice" / "clip.wav").is_file())
            self.assertFalse(workspace.archive.exists())
            self.assertTrue(workspace.source_manifest.is_file())

    def test_url_preserves_encoded_revision_and_path_without_query(self):
        target = cli_download.parse_url(
            "https://huggingface.co/owner/repo/resolve/release%2Fv1/folder/my%20model.gguf?download=true"
        )
        self.assertEqual(target, cli_download.HubFile("owner/repo", "folder/my model.gguf", "release/v1"))
        with self.assertRaises(ValueError):
            cli_download.parse_url("https://huggingface.co.example/owner/repo/blob/main/model.gguf")

    def test_cli_file_download_forwards_revision(self):
        cases = (
            (["--repo", "owner/repo", "--file", "model.gguf", "--revision", "v1"], "v1"),
            (["--url", "https://huggingface.co/owner/repo/blob/v2/model.gguf"], "v2"),
            (["--url", "https://huggingface.co/owner/repo/blob/v2/model.gguf", "--revision", "v3"], "v3"),
        )

        class Recorder:
            def __init__(self):
                self.calls: list[tuple[str, str, dict[str, object]]] = []

            def __call__(self, repo_id, filename, **kwargs):
                self.calls.append((repo_id, filename, kwargs))

        for args, revision in cases:
            with self.subTest(revision=revision):
                recorder = Recorder()
                cli_download.main([*args, "--yes"], file_download=recorder)
                self.assertEqual(len(recorder.calls), 1)
                self.assertEqual(recorder.calls[0][2]["revision"], revision)

    @fixture_processes()
    def test_import_does_not_create_download_directory(self):
        """the binding keeps the import from reading as unused, and proves the right module loaded."""
        code = (
            "import sys; seen = []; "
            "sys.addaudithook(lambda event, args: seen.append(event) if event in {'os.mkdir', 'os.makedirs'} else None); "
            "from src.download.models import download_catalog; "
            "assert download_catalog.__name__ == 'src.download.models.download_catalog', download_catalog.__name__; "
            "assert not seen, seen; print('ok')"
        )
        result = subprocess.run(
            [sys.executable, "-B", "-c", code],
            cwd=project_cfg.BASE_DIR,
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        self.assertEqual(result.stdout.strip(), "ok")

    def test_sdk_receives_file_revision(self):
        with CasePaths(__file__).temporary_directory() as folder:
            calls: list[dict[str, object]] = []

            def hub_download(**kwargs):
                calls.append(kwargs)
                return str(Path(folder) / "model.gguf")

            cli_download._download_file(
                "owner/repo", "model.gguf", revision="v1", local_dir=Path(folder), hub_download=hub_download
            )
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]["revision"], "v1")

    def test_failed_model_download_propagates_error(self):
        with CasePaths(__file__).temporary_directory() as folder:

            def fail(**_kwargs):
                raise RuntimeError("download failed")

            with self.assertRaisesRegex(RuntimeError, "download failed"):
                cli_download._download_file("owner/repo", "model.gguf", local_dir=Path(folder), hub_download=fail)

    def test_snapshot_download_uses_destination(self):
        with CasePaths(__file__).temporary_directory() as folder:
            calls: list[dict[str, object]] = []

            def snapshot_download(**kwargs):
                calls.append(kwargs)

            cli_download._download_snapshot(
                "owner/repo", revision="v2", local_dir=Path(folder), snapshot_download=snapshot_download
            )
            self.assertEqual(calls[-1]["local_dir"], str(Path(folder)))
            self.assertEqual(calls[-1]["revision"], "v2")

    def test_zero_memory_is_known_not_missing(self):
        self.assertEqual(gpu_memory.parse_memory_mb("0 MB"), 0.0)
        self.assertIsNone(gpu_memory.parse_memory_mb("0 unknown"))

    def test_kv_estimate_accounts_for_all_kv_heads(self):
        metadata = {
            "general.architecture": "llama",
            "llama.block_count": 2,
            "llama.attention.head_count_kv": 4,
            "llama.attention.key_length": 128,
            "llama.attention.value_length": 128,
        }
        self.assertEqual(_kv_cache_mib(metadata, 1024, 2), 4.0)

    def test_polystrata_lazy_command_sets_lazy_idle_and_switch_flags(self):
        from src.config.coding_agent import clients as agent_clients

        with CasePaths(__file__).temporary_directory() as folder:
            terminal = Path(folder)
            python = polystrata_lazy._python_path(terminal)
            server = terminal / "serve" / "server.py"
            config = terminal / agent_clients.POLYSTRATA_SERVICE.config_name
            for path in (python, server, config):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("", encoding="utf-8")
            with mock.patch("src.launchers.polystrata_lazy._terminal_dir", return_value=terminal):
                command = polystrata_lazy._command()
        self.assertIn("--lazy", command)
        self.assertEqual(
            command[command.index("--idle-unload") + 1], str(agent_clients.POLYSTRATA_SERVICE.idle_timeout_s)
        )
        self.assertIn("--switch-on-request", command)
        before_load = command[command.index("--before-load") + 1]
        self.assertIn("unload_proxy.py", before_load)
        self.assertIn("/unload", before_load)

    def test_polystrata_lazy_uses_bundled_python_when_venv_absent(self):
        with CasePaths(__file__).temporary_directory() as folder:
            terminal = Path(folder) / "terminal"
            bundled = Path(folder) / "python" / "bin" / f"python{polystrata_lazy.platform_api.EXECUTABLE_SUFFIX}"
            bundled.parent.mkdir(parents=True, exist_ok=True)
            bundled.write_text("", encoding="utf-8")
            self.assertEqual(polystrata_lazy._python_path(terminal), bundled)

    def test_polystrata_lazy_launch_clears_inherited_api_key(self):
        captured: dict[str, Any] = {}

        def launch_process(command: list[str], **kwargs: Any) -> object:
            captured["command"] = command
            captured.update(kwargs)
            return object()

        with (
            mock.patch("src.launchers.polystrata_lazy._command", return_value=["python", "server.py"]),
            mock.patch("src.launchers.polystrata_lazy._terminal_dir", return_value=Path(".")),
            mock.patch("src.launchers.polystrata_lazy.log_path", return_value=Path("polystrata.log")),
            mock.patch("src.launchers.polystrata_lazy.launch_util.launch_process", side_effect=launch_process),
        ):
            polystrata_lazy.launch()
        self.assertEqual(captured["env"], {"STRATA_API_KEY": None})
        self.assertEqual(captured["mode"], base_cfg.ConsoleTerminalLaunchMode.SPLIT_INDEPENDENT)

    def test_polystrata_proxy_start_hides_the_listener(self):
        calls: list[tuple[str, str, list[str] | None, object]] = []

        def launch(module: str, title: str, *, extra_args: list[str] | None = None, mode: object = None) -> Any:
            calls.append((module, title, extra_args, mode))
            return None

        polystrata_proxy.start(port=9988, launch=launch)
        self.assertEqual(
            calls,
            [
                (
                    polystrata_proxy.MODULE,
                    polystrata_proxy.TITLE,
                    ["--port", "9988"],
                    base_cfg.ConsoleTerminalLaunchMode.MERGE,
                )
            ],
        )

    def test_polystrata_proxy_opens_a_visible_backend_and_unloads_it(self):
        response = SimpleNamespace(ok=True, status_code=200)
        modes: list[object] = []

        process = _AliveFakeProcess()

        def launch(**kwargs: Any) -> _AliveFakeProcess:
            modes.append(kwargs["mode"])
            return process

        def kill_tree(pid: int) -> None:
            process.alive = False

        backend = polystrata_proxy.Backend(8081, 60)
        with (
            mock.patch("src.launchers.polystrata_proxy.polystrata_lazy.launch", side_effect=launch),
            mock.patch("src.launchers.polystrata_proxy.requests.get", return_value=response),
            mock.patch("src.launchers.proxy_lazy.kill_process_tree", side_effect=kill_tree),
            mock.patch("src.launchers.proxy_lazy.kill_processes_on_ports"),
        ):
            backend.acquire()
            self.assertTrue(backend.loaded)
            self.assertEqual(backend.unload_waiting(0.01), "busy")
            backend.release()
            self.assertEqual(backend.unload_waiting(0), "unloaded")
        self.assertEqual(modes, [base_cfg.ConsoleTerminalLaunchMode.SPLIT_INDEPENDENT])
        self.assertFalse(backend.loaded)

    def test_proxy_request_model_reads_json_body(self):
        self.assertEqual(llamacpp_proxy._request_model(b'{"model": "Muse-Glimmer"}'), "Muse-Glimmer")
        self.assertIsNone(llamacpp_proxy._request_model(b"not json"))
        self.assertIsNone(llamacpp_proxy._request_model(b'{"messages": []}'))

    def test_proxy_lists_distinct_model_aliases_and_resolves_each(self):
        qwen = SimpleNamespace(name="qwen4", alias="Qwen4-35B", port=9991)
        glimmer = SimpleNamespace(name="glimmer", alias="Muse-Glimmer-1.5-30B", port=9991)
        duplicate = SimpleNamespace(name="glimmer-offload", alias="Muse-Glimmer-1.5-30B", port=9991)
        backend = llamacpp_proxy.Backend(cast(Any, [qwen, glimmer, duplicate]), 60)
        self.assertEqual(backend.model_ids, ["Qwen4-35B", "Muse-Glimmer-1.5-30B"])
        self.assertIs(backend.resolve("muse-glimmer-1.5-30b"), glimmer)
        self.assertIs(backend.resolve("glimmer"), glimmer)
        self.assertIs(backend.resolve(None), qwen)
        with self.assertRaises(llamacpp_proxy.UnknownModelError) as caught:
            backend.resolve("missing-model")
        self.assertEqual(caught.exception.available, backend.model_ids)

    def test_proxy_switches_profile_on_request_and_starts_requested_one(self):
        qwen = SimpleNamespace(name="qwen4", alias="Qwen4-35B", port=9991)
        glimmer = SimpleNamespace(name="glimmer", alias="Muse-Glimmer-1.5-30B", port=9991)
        started: list[SimpleNamespace] = []
        stopped: list[str] = []

        class FakeProcess:
            pid = 1234

            def poll(self):
                return None

        def launch(*, conf: Any, mode: object) -> FakeProcess:
            started.append(conf)
            return FakeProcess()

        def stop(self: llamacpp_proxy.Backend) -> None:
            stopped.append(self.conf.name)
            self._proc = None

        backend = llamacpp_proxy.Backend(cast(Any, [qwen, glimmer]), 60)
        response = SimpleNamespace(ok=True, status_code=200, json=lambda: {"status": "not loaded"})
        with (
            mock.patch("src.launchers.llamacpp.llamacpp_proxy.llamacpp.launch", side_effect=launch),
            mock.patch("src.launchers.llamacpp.llamacpp_proxy.Backend._stop", stop),
            mock.patch("src.launchers.llamacpp.llamacpp_proxy.requests.post", return_value=response) as _post,
        ):
            backend.acquire("Qwen4-35B")
            backend.release()
            backend.acquire("Muse-Glimmer-1.5-30B")
            backend.release()
        self.assertEqual([conf.name for conf in started], ["qwen4", "glimmer"])
        self.assertEqual(stopped, ["qwen4"])
        self.assertEqual(backend.conf.name, "glimmer")

    def test_proxy_unloads_polystrata_before_starting_a_profile(self):
        conf = SimpleNamespace(name="qwen4", alias="Qwen4-35B", port=9991)
        response = SimpleNamespace(ok=True, status_code=200, json=lambda: {"status": "unloaded"})
        calls: list[tuple[str, dict[str, Any]]] = []

        def post(url: str, **kwargs: Any) -> Any:
            calls.append((url, kwargs))
            return response

        started: list[object] = []
        backend = llamacpp_proxy.Backend(cast(Any, [conf]), 60)
        with (
            mock.patch("src.launchers.llamacpp.llamacpp_proxy.requests.post", side_effect=post),
            mock.patch(
                "src.launchers.llamacpp.llamacpp_proxy.llamacpp.launch", side_effect=_llama_launch_recorder(started)
            ),
        ):
            backend.acquire("Qwen4-35B")
            backend.release()
        self.assertEqual(len(started), 1)
        self.assertEqual(calls[0][0], "http://127.0.0.1:8080/v1/unload")
        self.assertEqual(calls[0][1]["params"], {"wait": 90})
        self.assertEqual(calls[0][1]["json"], {})

    def test_proxy_unload_waits_for_in_flight_then_stops_the_model(self):
        conf = SimpleNamespace(name="qwen4", alias="Qwen4-35B", port=9991)
        response = SimpleNamespace(ok=True, status_code=200, json=lambda: {"status": "not loaded"})

        process = _AliveFakeProcess()

        def launch(*, conf: Any, mode: object) -> _AliveFakeProcess:
            return process

        def kill_tree(pid: int) -> None:
            process.alive = False

        backend = llamacpp_proxy.Backend(cast(Any, [conf]), 60)
        with (
            mock.patch("src.launchers.llamacpp.llamacpp_proxy.requests.post", return_value=response),
            mock.patch("src.launchers.llamacpp.llamacpp_proxy.llamacpp.launch", side_effect=launch),
            mock.patch("src.launchers.proxy_lazy.kill_process_tree", side_effect=kill_tree),
            mock.patch("src.launchers.proxy_lazy.kill_processes_on_ports"),
        ):
            backend.acquire("Qwen4-35B")
            self.assertEqual(backend.unload_waiting(0.01), "busy")
            backend.release()
            self.assertEqual(backend.unload_waiting(0), "unloaded")
        self.assertFalse(backend.loaded)

    def test_proxy_refuses_to_load_while_polystrata_is_busy(self):
        conf = SimpleNamespace(name="qwen4", alias="Qwen4-35B", port=9991)
        response = SimpleNamespace(ok=True, status_code=200, json=lambda: {"status": "busy"})

        started: list[object] = []
        backend = llamacpp_proxy.Backend(cast(Any, [conf]), 60)
        with (
            mock.patch("src.launchers.llamacpp.llamacpp_proxy.requests.post", return_value=response),
            mock.patch(
                "src.launchers.llamacpp.llamacpp_proxy.llamacpp.launch", side_effect=_llama_launch_recorder(started)
            ),
            self.assertRaisesRegex(RuntimeError, "PolyStrata is still busy"),
        ):
            backend.acquire("Qwen4-35B")
        self.assertEqual(started, [])

    def test_proxy_start_forwards_custom_port(self):
        calls: list[tuple[str, str, list[str] | None]] = []

        def launch(module: str, title: str, *, extra_args: list[str] | None = None) -> Any:
            calls.append((module, title, extra_args))
            return None

        llamacpp_proxy.start(argparse.Namespace(), port=9988, config_argv=lambda _args: [], launch=launch)
        self.assertEqual(calls, [("src.launchers.llamacpp.llamacpp_proxy", llamacpp_proxy.TITLE, ["--port", "9988"])])

    def test_failed_llama_readiness_stops_new_process(self):
        class FakeMonitor:
            def __init__(self, log_file: Path):
                self.log_file = log_file

            def wait_ready(self, _port: int, _process: object) -> bool:
                return False

        class FakeProcess:
            pid = 1234

            def __init__(self):
                self.waits: list[float | None] = []

            def poll(self):
                return None

            def wait(self, timeout: float | None = None):
                self.waits.append(timeout)
                return 0

        process = FakeProcess()
        launched: list[tuple[list[str], dict[str, object]]] = []
        stopped: list[int] = []

        def launch(command: list[str], **kwargs: object) -> Any:
            launched.append((command, kwargs))
            return process

        with CasePaths(__file__).temporary_directory() as folder, self.assertRaises(TimeoutError):
            llamacpp.launch(
                log_dir=Path(folder),
                launch_process_fn=launch,
                monitor_factory=FakeMonitor,
                kill_tree=stopped.append,
                gpu_device_id=lambda _exe: "Vulkan0",
            )
        self.assertEqual(len(launched), 1)
        self.assertEqual(stopped, [1234])
        self.assertEqual(process.waits, [10])

    def test_silence_cache_is_not_reused_for_another_source(self):
        calls: list[Path] = []

        def detect(mp3_path: Path, _noise_db: float, _min_dur: float):
            calls.append(mp3_path)
            return subprocess.CompletedProcess(["ffmpeg"], 0, "", "silence_start: 0\nsilence_end: 1\n")

        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            first, second, cache = root / "first.mp3", root / "second.mp3", root / "cache.json"
            first.write_bytes(b"first")
            second.write_bytes(b"second")
            split_from_csv._detect_silences(first, -30, 0.3, cache, detector=detect)
            split_from_csv._detect_silences(first, -30, 0.3, cache, detector=detect)
            self.assertEqual(len(calls), 1)
            split_from_csv._detect_silences(second, -30, 0.3, cache, detector=detect)
            self.assertEqual(len(calls), 2)

    def test_proxy_closes_listener_when_serving_fails(self):
        servers: list[Any] = []

        class FakeServer:
            def __init__(self, _address: tuple[str, int], _handler: object):
                self.closed = False
                servers.append(self)

            def __enter__(self):
                return self

            def __exit__(self, *_exc: object):
                self.closed = True
                return False

            def serve_forever(self):
                raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            proxy_util.serve_proxy(
                llamacpp_proxy.Handler, "127.0.0.1", 9988, "unused", "test", server_factory=FakeServer
            )
        self.assertEqual(len(servers), 1)
        self.assertTrue(servers[0].closed)

    def test_the_gateway_accepts_either_loopback_name_on_its_own_port(self):
        """the page can be opened on localhost or 127.0.0.1. Both are this listener."""
        self.assertTrue(proxy_util.same_workspace_origin("http://localhost:8895", "127.0.0.1:8895"))
        self.assertTrue(proxy_util.same_workspace_origin("http://127.0.0.1:8895", "localhost:8895"))
        self.assertTrue(proxy_util.same_workspace_origin(None, "127.0.0.1:8895"))

    def test_the_gateway_refuses_another_host_or_port(self):
        self.assertFalse(proxy_util.same_workspace_origin("http://other.invalid", "localhost:8895"))
        self.assertFalse(proxy_util.same_workspace_origin("http://localhost:9000", "localhost:8895"))
        self.assertFalse(proxy_util.same_workspace_origin("file:///page.html", "localhost:8895"))


if __name__ == "__main__":
    with timed("shared/shared_contracts"):
        unittest.main()
