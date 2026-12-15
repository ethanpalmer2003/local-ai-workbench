"""Strata/Pi API selection, credential handling and backend ownership without inference."""

import json
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from scripts.config.strata import connections
from scripts.launchers import launch_util
from scripts.launchers.strata import strata_pi
from scripts.tests.shared.paths import CasePaths
from scripts.tests.shared.process_fixtures import running_process


def connection(port: int = 18501) -> connections.StrataConnection:
    return connections.StrataConnection(Path("saved.json"), {"model_name": "swift", "args": []}, port, "test-key")


MODEL = {"id": "swift", "meta": {"n_ctx": 32768}, "architecture": {"input_modalities": ["text"]}}


def answer(payload: dict[str, object], status: int = 200) -> requests.Response:
    """A real response object: `.json()`, `.ok` and the status branch all behave as they do live."""
    response = requests.Response()
    response.status_code = status
    response.url = "http://127.0.0.1/v1/models"
    response._content = json.dumps(payload).encode()
    return response


class StrataPiTests(unittest.TestCase):
    def test_config_discovery_handles_redirected_local_appdata(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            source = (
                root
                / "AppData"
                / "Local"
                / "Strata"
                / "install"
                / f"strata-{strata_pi.agent_clients.STRATA_SERVICE.model}.json"
            )
            source.parent.mkdir(parents=True)
            source.write_text(
                json.dumps({"model_name": strata_pi.agent_clients.STRATA_SERVICE.model_name, "port": 8080}),
                encoding="utf-8",
            )
            with (
                patch.object(strata_pi.Path, "home", return_value=root),
                patch.object(strata_pi.agent_clients.STRATA_SERVICE, "config_path", root / "missing.json"),
                patch.dict(connections.os.environ, {"LOCALAPPDATA": str(root / "sandbox-local")}),
            ):
                saved = connections.saved_connections()
            self.assertEqual([entry.config_path for entry in saved], [source])

    def test_project_config_is_used_before_desktop_discovery(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "server.json"
            path.write_text(json.dumps({"model_name": "swift", "port": 18501}), encoding="utf-8")
            with patch.object(strata_pi.agent_clients.STRATA_SERVICE, "config_path", path):
                saved = connections.saved_connections()
            self.assertEqual([entry.config_path for entry in saved], [path])

    def test_context_override_rewrites_max_context_and_writes_a_variant(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            saved = connection()
            saved.config_path = root / "saved.json"
            saved.config.update(
                {
                    "args": ["--native", "model.gguf", "--max-context", "32768"],
                    "args_written": ["--native", "model.gguf", "--max-context", "32768"],
                    "args_derived": ["--native", "model.gguf", "--max-context", "32768"],
                    "model_name": "swift",
                    "log": "engine.log",
                }
            )
            saved.config_path.write_text(json.dumps(saved.config), encoding="utf-8")
            variant = connections.with_context(saved, 65536, folder=root / "variants")
            expected = ["--native", "model.gguf", "--max-context", "65536"]
            self.assertEqual(variant.config["args"], expected)
            self.assertEqual(variant.config["args_written"], expected)
            self.assertEqual(variant.config["args_derived"], expected)
            self.assertEqual(variant.config["model_name"], "swift")
            self.assertEqual(variant.config["log"], "engine-65536.log")
            self.assertEqual(variant.port, saved.port)
            self.assertEqual(variant.api_key, saved.api_key)
            self.assertEqual(json.loads(variant.config_path.read_text(encoding="utf-8")), variant.config)
            self.assertEqual(variant.config_path.parent, root / "variants")

    def test_context_override_appends_max_context_when_the_config_omits_it(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            saved = connection()
            saved.config_path = root / "saved.json"
            saved.config["args"] = ["--native", "model.gguf"]
            variant = connections.with_context(saved, 65536, folder=root / "variants")
            self.assertEqual(variant.config["args"][-2:], ["--max-context", "65536"])

    def test_a_running_backend_at_another_context_is_refused(self):
        with (
            patch.object(strata_pi, "ready_model", return_value=MODEL),
            self.assertRaisesRegex(RuntimeError, "already serving 32768"),
        ):
            strata_pi.running_connection([connection()], 65536)

    def test_model_probe_uses_auth_and_rejects_a_different_model(self):
        with patch.object(strata_pi.requests, "get", return_value=answer({"data": [MODEL]})) as get:
            self.assertEqual(strata_pi.ready_model(connection()), MODEL)
            self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer test-key")
        with (
            patch.object(strata_pi.requests, "get", return_value=answer({"data": [{"id": "other"}]})),
            self.assertRaisesRegex(RuntimeError, "different model"),
        ):
            strata_pi.ready_model(connection())

    def test_auth_failure_is_not_treated_as_a_stopped_server(self):
        with (
            patch.object(strata_pi.requests, "get", return_value=answer({}, status=401)),
            self.assertRaisesRegex(RuntimeError, "HTTP 401"),
        ):
            strata_pi.ready_model(connection())

    def test_pi_provider_preserves_other_providers_and_does_not_save_the_key(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            path = root / "models.json"
            path.write_text(json.dumps({"providers": {"llamacpp": {"apiKey": "noop"}}}), encoding="utf-8")
            with patch.object(strata_pi.agent_clients.PI_CLIENT, "agent_dir", root):
                command = strata_pi.pi_command(connection(), MODEL)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("llamacpp", data["providers"])
            self.assertEqual(data["providers"]["strata"]["apiKey"], "${STRATA_API_KEY}")
            self.assertNotIn("test-key", path.read_text(encoding="utf-8"))
            self.assertEqual(data["providers"]["strata"]["models"][0]["contextWindow"], 32768)
            self.assertEqual(command[-4:], ["--provider", "strata", "--model", "swift"])

    def test_owned_backend_reads_native_config_and_keeps_credentials_in_memory(self):
        saved = connection()
        saved.config.update({"vram_reserve_mib": 512, "args": ["--expert-cache", "auto", "--mmap-experts"]})
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            saved.config_path = root / "saved.json"
            saved.config_path.write_text(json.dumps(saved.config), encoding="utf-8")
            original = saved.config_path.read_bytes()
            with (
                patch.object(strata_pi, "LOG_DIR", root / "logs"),
                patch.dict(connections.os.environ, {"STRATA_API_KEY": "test-env-key"}),
            ):
                ready = strata_pi.prepare_backend(saved)
            self.assertEqual(ready.config_path, saved.config_path)
            self.assertEqual(ready.config, saved.config)
            self.assertEqual(ready.api_key, "test-env-key")
            self.assertEqual(ready.port, strata_pi.agent_clients.STRATA_SERVICE.port)
            self.assertEqual(saved.config_path.read_bytes(), original)
            self.assertEqual(list((root / "logs").iterdir()), [])

    def test_engine_switches_from_the_config_reach_the_engine_process(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            saved = connection()
            saved.config["env"] = {"STRATA_HIP_WMMA": "1", "STRATA_PREFILL_RING": 96}
            saved.config_path = root / "saved.json"
            saved.config_path.write_text(json.dumps(saved.config), encoding="utf-8")
            with (
                patch.object(launch_util, "launch_process", return_value=Mock()) as launch,
                patch.object(Path, "is_file", return_value=True),
            ):
                strata_pi.start_backend(saved)
            command = launch.call_args.args[0]
            resolved = Path(command[command.index("--config") + 1])
            self.assertNotIn("{AI_ROOT}", resolved.read_text(encoding="utf-8"))
        environment = launch.call_args.kwargs["env"]
        self.assertEqual(environment["STRATA_HIP_WMMA"], "1")
        self.assertEqual(environment["STRATA_PREFILL_RING"], "96")
        self.assertEqual(environment["STRATA_API_KEY"], saved.api_key)

    def test_backend_only_launch_rejects_inherited_mcp_servers(self):
        for key in ("mcp_servers", "mcpServers"):
            saved = connection()
            saved.config[key] = {"tools": {"command": "unused"}}
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "backend-only"):
                strata_pi.prepare_backend(saved)

    def run_launcher(
        self, ready: bool, startup_error: bool = False, api_key: str = "test-key"
    ) -> tuple[Mock, Mock, Mock]:
        process = running_process(pid=123)
        with ExitStack() as stack:
            root = Path(stack.enter_context(CasePaths(__file__).temporary_directory()))
            saved = connection()
            saved.api_key = api_key
            saved.config_path = root / "saved.json"
            saved.config_path.write_text("{}", encoding="utf-8")
            stack.enter_context(patch("builtins.print"))
            stack.enter_context(patch("scripts.shared.execution_context.execution_context", return_value={}))
            stack.enter_context(patch.object(connections, "saved_connections", return_value=[saved]))
            stack.enter_context(patch.object(strata_pi, "ready_model", return_value=MODEL if ready else None))
            stack.enter_context(patch.object(launch_util, "backend_running", return_value=False))
            start = stack.enter_context(patch.object(strata_pi, "start_backend", return_value=process))
            stop = stack.enter_context(patch.object(launch_util, "kill_process_tree"))
            stack.enter_context(patch.object(strata_pi, "prepare_backend", return_value=connection()))
            wait = stack.enter_context(patch.object(strata_pi, "wait_for_model", return_value=MODEL))
            if startup_error:
                wait.side_effect = TimeoutError("startup failed")
            stack.enter_context(patch.object(strata_pi, "prepare_pi_env", return_value={}))
            stack.enter_context(patch.object(strata_pi, "pi_command", return_value=["pi"]))
            client = stack.enter_context(patch.object(strata_pi.subprocess, "run"))
            if startup_error:
                with self.assertRaisesRegex(TimeoutError, "startup failed"):
                    strata_pi.main([])
            else:
                strata_pi.main(["--", "--continue"])
        return start, stop, client

    def test_reused_backend_is_never_started_or_stopped(self):
        start, stop, client = self.run_launcher(ready=True)
        start.assert_not_called()
        stop.assert_not_called()
        self.assertEqual(client.call_args.args[0], ["pi", "--continue"])
        self.assertEqual(client.call_args.kwargs["env"]["STRATA_API_KEY"], "test-key")

    def test_owned_backend_stops_on_exit_and_on_failed_startup(self):
        for startup_error in (False, True):
            with self.subTest(startup_error=startup_error):
                start, stop, client = self.run_launcher(ready=False, startup_error=startup_error)
                start.assert_called_once()
                stop.assert_called_once_with(123, ports=18501)
                self.assertEqual(client.call_count, 0 if startup_error else 1)

    def test_unauthenticated_local_backend_still_has_a_usable_pi_provider(self):
        _, _, client = self.run_launcher(ready=True, api_key="")
        self.assertEqual(client.call_args.kwargs["env"]["STRATA_API_KEY"], "noop")


if __name__ == "__main__":
    unittest.main()
