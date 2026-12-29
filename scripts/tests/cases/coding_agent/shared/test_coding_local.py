"""Harness local route follows the default coding backend, not a hardcoded framework."""

import unittest
from types import SimpleNamespace
from typing import Any
from unittest import mock

from scripts.config.coding_agent import clients as agent_clients
from scripts.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from scripts.launchers import coding_local
from scripts.launchers.workbench import harnesses
from scripts.tests.shared.process_fixtures import running_process

MODEL: dict[str, Any] = {
    "id": "qwen4-35b-a3b-ud-iq4_xs",
    "name": "Qwen4",
    "meta": {"n_ctx": 131072},
    "architecture": {"input_modalities": ["text"]},
}


def response(payload: dict[str, Any], status: int = 200) -> Any:
    return SimpleNamespace(status_code=status, ok=200 <= status < 300, json=lambda: payload)


class CodingLocalTests(unittest.TestCase):
    def test_default_provider_follows_the_default_stack(self):
        self.assertEqual(coding_local.default_framework(), DEFAULT_FRAMEWORKS["llm-coding"])
        self.assertEqual(coding_local.default_framework(), "polystrata")
        self.assertEqual(coding_local.default_provider_id(), "polystrata")
        self.assertTrue(coding_local.is_local_provider_id("polystrata"))
        self.assertTrue(coding_local.is_local_provider_id("strata"))
        self.assertTrue(coding_local.is_local_provider_id("llamacpp"))
        self.assertFalse(coding_local.is_local_provider_id("openrouter"))

    def test_polystrata_provider_reads_its_model_and_context(self):
        provider = coding_local._polystrata_provider(8080, MODEL)
        self.assertEqual(provider.provider, "polystrata")
        self.assertEqual(provider.base_url, "http://127.0.0.1:8080/v1")
        self.assertEqual(provider.key_env, agent_clients.POLYSTRATA_API_KEY_ENV)
        self.assertEqual(provider.model, MODEL["id"])
        self.assertEqual(provider.context_window, 131072)

    def test_polystrata_ready_model_accepts_loading_and_rejects_bad_status(self):
        self.assertEqual(
            coding_local._polystrata_ready_model(8080, getter=lambda *_a, **_k: response({"data": [MODEL]})), MODEL
        )
        self.assertIsNone(coding_local._polystrata_ready_model(8080, getter=lambda *_a, **_k: response({}, 503)))
        self.assertIsNone(coding_local._polystrata_ready_model(8080, getter=lambda *_a, **_k: response({"data": []})))
        with self.assertRaisesRegex(RuntimeError, "HTTP 401"):
            coding_local._polystrata_ready_model(8080, getter=lambda *_a, **_k: response({}, 401))

    def test_ensure_uses_a_ready_polystrata_without_starting_it(self):
        with (
            mock.patch("scripts.launchers.coding_local.default_framework", return_value="polystrata"),
            mock.patch("scripts.launchers.coding_local._polystrata_ready_model", return_value=MODEL),
        ):
            local = coding_local.ensure_local_provider()
        self.assertEqual(local.provider.provider, "polystrata")
        self.assertEqual(local.api_key, "noop")
        self.assertIsNone(local.process)
        self.assertEqual(local.port, agent_clients.POLYSTRATA_SERVICE.port)

    def test_ensure_starts_the_polystrata_launcher_when_absent(self):
        process = running_process(pid=42)
        with (
            mock.patch("scripts.launchers.coding_local.default_framework", return_value="polystrata"),
            mock.patch("scripts.launchers.coding_local._polystrata_ready_model", return_value=None),
            mock.patch("scripts.launchers.launch_util.port_listening", return_value=False),
            mock.patch("scripts.launchers.coding_local._start_polystrata", return_value=process),
            mock.patch("scripts.launchers.coding_local._wait_polystrata", return_value=MODEL),
        ):
            local = coding_local.ensure_local_provider()
        self.assertIs(local.process, process)
        self.assertEqual(local.provider.provider, "polystrata")

    def test_ensure_refuses_an_occupied_non_polystrata_port(self):
        with (
            mock.patch("scripts.launchers.coding_local.default_framework", return_value="polystrata"),
            mock.patch("scripts.launchers.coding_local._polystrata_ready_model", return_value=None),
            mock.patch("scripts.launchers.launch_util.port_listening", return_value=True),
            self.assertRaisesRegex(RuntimeError, "occupied"),
        ):
            coding_local.ensure_local_provider()

    def test_strata_stays_available_when_the_default_stack_selects_it(self):
        local = SimpleNamespace(process=None, connection=SimpleNamespace(port=18501), model=MODEL)
        provider = agent_clients.NonlocalProviderSettings(
            provider="strata",
            label="Local Qwen4",
            base_url="http://127.0.0.1:18501/v1",
            key_envs=("STRATA_API_KEY",),
            model="qwen4",
            model_label="Qwen4",
        )
        with (
            mock.patch("scripts.launchers.coding_local.default_framework", return_value="strata"),
            mock.patch("scripts.launchers.coding_local.strata_pi.ensure_local_model", return_value=local),
            mock.patch("scripts.launchers.coding_local.strata_pi.local_provider", return_value=provider),
            mock.patch("scripts.launchers.coding_local.strata_pi.local_api_key", return_value="test-key"),
        ):
            result = coding_local.ensure_local_provider()
        self.assertEqual(result.provider.provider, "strata")
        self.assertEqual(result.api_key, "test-key")
        self.assertEqual(result.port, 18501)

    def test_unsupported_default_backend_is_reported(self):
        with (
            mock.patch("scripts.launchers.coding_local.default_framework", return_value="llamacpp"),
            self.assertRaisesRegex(RuntimeError, "no local harness provider"),
        ):
            coding_local.ensure_local_provider()

    def test_workbench_local_harness_route_asks_coding_local(self):
        provider = agent_clients.NonlocalProviderSettings(
            provider="polystrata",
            label="Local Qwen4",
            base_url="http://127.0.0.1:8080/v1",
            key_envs=(agent_clients.POLYSTRATA_API_KEY_ENV,),
            model=MODEL["id"],
            model_label="Qwen4",
        )
        local = coding_local.LocalProvider(provider, "noop")
        with mock.patch("scripts.launchers.coding_local.ensure_local_provider", return_value=local):
            result_provider, api_key = harnesses._ensure_local_provider()
        self.assertEqual(result_provider.provider, "polystrata")
        self.assertEqual(api_key, "noop")


if __name__ == "__main__":
    unittest.main()
