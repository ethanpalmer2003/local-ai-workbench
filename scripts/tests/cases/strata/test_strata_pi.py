"""Strata/Pi API selection, credential handling and backend ownership without inference."""

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any

import requests

from scripts.config.strata import connections
from scripts.launchers.strata import strata_pi
from scripts.tests.shared.paths import CasePaths
from scripts.tests.shared.process_fixtures import running_process


def connection(port: int = 18501) -> connections.StrataConnection:
    return connections.StrataConnection(Path("saved.json"), {"model_name": "qwen4", "args": []}, port, "test-key")


MODEL: dict[str, Any] = {"id": "qwen4", "meta": {"n_ctx": 131072}, "architecture": {"input_modalities": ["text"]}}
type Calls = dict[str, list[tuple[tuple[Any, ...], dict[str, Any]]]]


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
            discovery = connections.Discovery(
                home=root, local_appdata=str(root / "sandbox-local"), service_config=root / "missing.json"
            )
            saved = connections.saved_connections(discovery=discovery)
            self.assertEqual([entry.config_path for entry in saved], [source])

    def test_project_config_is_used_before_desktop_discovery(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "server.json"
            path.write_text(json.dumps({"model_name": "qwen4", "port": 18501}), encoding="utf-8")
            saved = connections.saved_connections(discovery=connections.Discovery(service_config=path))
            self.assertEqual([entry.config_path for entry in saved], [path])

    def test_context_override_rewrites_max_context_and_writes_a_variant(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            saved = connection()
            saved.config_path = root / "saved.json"
            saved.config.update(
                {
                    "args": ["--native", "model.gguf", "--max-context", "131072"],
                    "args_written": ["--native", "model.gguf", "--max-context", "131072"],
                    "args_derived": ["--native", "model.gguf", "--max-context", "131072"],
                    "model_name": "qwen4",
                    "log": "engine.log",
                }
            )
            saved.config_path.write_text(json.dumps(saved.config), encoding="utf-8")
            variant = connections.with_context(saved, 262144, folder=root / "variants")
            expected = ["--native", "model.gguf", "--max-context", "262144"]
            self.assertEqual(variant.config["args"], expected)
            self.assertEqual(variant.config["args_written"], expected)
            self.assertEqual(variant.config["args_derived"], expected)
            self.assertEqual(variant.config["model_name"], "qwen4")
            self.assertEqual(variant.config["log"], "engine-262144.log")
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
            variant = connections.with_context(saved, 262144, folder=root / "variants")
            self.assertEqual(variant.config["args"][-2:], ["--max-context", "262144"])

    def test_a_running_backend_at_another_context_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "already serving 131072"):
            strata_pi._running_connection([connection()], 262144, ready=lambda _conn: MODEL)

    def test_model_probe_uses_auth_and_rejects_a_different_model(self):
        calls: list[dict[str, Any]] = []

        def getter(url: str, **kwargs: Any) -> requests.Response:
            calls.append({"url": url, **kwargs})
            return answer({"data": [MODEL]})

        self.assertEqual(strata_pi.ready_model(connection(), getter=getter), MODEL)
        self.assertEqual(calls[0]["headers"]["Authorization"], "Bearer test-key")
        with self.assertRaisesRegex(RuntimeError, "different model"):
            strata_pi.ready_model(connection(), getter=lambda *_args, **_kwargs: answer({"data": [{"id": "other"}]}))

    def test_auth_failure_is_not_treated_as_a_stopped_server(self):
        with self.assertRaisesRegex(RuntimeError, "HTTP 401"):
            strata_pi.ready_model(connection(), getter=lambda *_args, **_kwargs: answer({}, status=401))

    def test_pi_provider_preserves_other_providers_and_does_not_save_the_key(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            path = root / "models.json"
            path.write_text(json.dumps({"providers": {"llamacpp": {"apiKey": "noop"}}}), encoding="utf-8")
            command = strata_pi._pi_command(connection(), MODEL, agent_dir=root)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("llamacpp", data["providers"])
            self.assertEqual(data["providers"]["strata"]["apiKey"], "${STRATA_API_KEY}")
            self.assertNotIn("test-key", path.read_text(encoding="utf-8"))
            self.assertEqual(data["providers"]["strata"]["models"][0]["contextWindow"], 131072)
            self.assertEqual(command[-4:], ["--provider", "strata", "--model", "qwen4"])

    def test_owned_backend_reads_native_config_and_keeps_credentials_in_memory(self):
        saved = connection()
        saved.config.update({"vram_reserve_mib": 512, "args": ["--expert-cache", "auto", "--mmap-experts"]})
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            saved.config_path = root / "saved.json"
            saved.config_path.write_text(json.dumps(saved.config), encoding="utf-8")
            original = saved.config_path.read_bytes()
            ready = strata_pi._prepare_backend(saved, log_dir=root / "logs", api_key="test-env-key")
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
            launches: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

            def launch(*args: Any, **kwargs: Any) -> Any:
                launches.append((args, kwargs))
                return running_process(pid=1)

            strata_pi.start_backend(saved, executable=Path("python"), launcher=launch, generated_dir=root / "generated")
            command = launches[0][0][0]
            self.assertIsInstance(command, list)
            resolved = Path(command[command.index("--config") + 1])
            self.assertNotIn("{AI_ROOT}", resolved.read_text(encoding="utf-8"))
            environment = launches[0][1]["env"]
            self.assertEqual(environment["STRATA_HIP_WMMA"], "1")
            self.assertEqual(environment["STRATA_PREFILL_RING"], "96")
            self.assertEqual(environment["STRATA_API_KEY"], saved.api_key)

    def test_backend_only_launch_rejects_inherited_mcp_servers(self):
        for key in ("mcp_servers", "mcpServers"):
            saved = connection()
            saved.config[key] = {"tools": {"command": "unused"}}
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "backend-only"):
                strata_pi._prepare_backend(saved)

    def run_launcher(self, ready: bool, startup_error: bool = False, api_key: str = "test-key") -> Calls:
        process = running_process(pid=123)
        calls: Calls = {"start": [], "stop": [], "client": []}
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            saved = connection()
            saved.api_key = api_key
            saved.config_path = root / "saved.json"
            saved.config_path.write_text("{}", encoding="utf-8")

            def start_backend(_conn: object) -> Any:
                calls["start"].append(((), {}))
                return process

            def wait_for_model(_conn: object, _process: object) -> dict[str, Any]:
                if startup_error:
                    raise TimeoutError("startup failed")
                return MODEL

            def run_client(*args: object, **kwargs: object) -> None:
                calls["client"].append((args, kwargs))

            def kill(*args: object, **kwargs: object) -> None:
                calls["stop"].append((args, kwargs))

            seams = strata_pi.MainSeams(
                context=lambda: {},
                saved=lambda _path: [saved],
                ready=lambda _conn: MODEL if ready else None,
                backend_running=lambda _port: False,
                prepare_backend=lambda conn: conn,
                start_backend=start_backend,
                wait_for_model=wait_for_model,
                prepare_pi_env=lambda: {},
                pi_command=lambda _conn, _model: ["pi"],
                run_client=run_client,
                kill=kill,
                report_exit=lambda *_args: None,
            )
            with redirect_stdout(io.StringIO()):
                if startup_error:
                    with self.assertRaisesRegex(TimeoutError, "startup failed"):
                        strata_pi.main(["--client", "pi"], seams=seams)
                else:
                    strata_pi.main(["--client", "pi", "--", "--continue"], seams=seams)
        return calls

    def test_reused_backend_is_never_started_or_stopped(self):
        calls = self.run_launcher(ready=True)
        self.assertEqual(calls["start"], [])
        self.assertEqual(calls["stop"], [])
        args, kwargs = calls["client"][0]
        self.assertEqual(args[0], ["pi", "--continue"])
        self.assertEqual(kwargs["env"]["STRATA_API_KEY"], "test-key")

    def test_owned_backend_stops_on_exit_and_on_failed_startup(self):
        for startup_error in (False, True):
            with self.subTest(startup_error=startup_error):
                calls = self.run_launcher(ready=False, startup_error=startup_error)
                self.assertEqual(len(calls["start"]), 1)
                stop_args, stop_kwargs = calls["stop"][0]
                self.assertEqual(stop_args, (123,))
                self.assertEqual(stop_kwargs, {"ports": 18501})
                self.assertEqual(len(calls["client"]), 0 if startup_error else 1)

    def test_local_provider_names_the_strata_route(self):
        provider = strata_pi.local_provider(connection(), MODEL)
        self.assertEqual(provider.provider, "strata")
        self.assertEqual(provider.label, "Local Qwen4")
        self.assertEqual(provider.base_url, "http://127.0.0.1:18501/v1")
        self.assertEqual(provider.model, "qwen4")
        self.assertEqual(strata_pi.local_api_key(connection()), "test-key")

    def test_unauthenticated_local_backend_still_has_a_usable_pi_provider(self):
        calls = self.run_launcher(ready=True, api_key="")
        _args, kwargs = calls["client"][0]
        self.assertEqual(kwargs["env"]["STRATA_API_KEY"], "noop")


if __name__ == "__main__":
    unittest.main()
