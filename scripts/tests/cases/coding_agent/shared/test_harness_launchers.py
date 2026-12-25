"""Local qwen4 and nonlocal DeepSeek harness setup without starting a server or model."""

import json
import os
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import yaml

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_settings
from scripts.launchers import coding_clients
from scripts.launchers.coding_agent import paseo, paseo_provider
from scripts.launchers.llamacpp import llamacpp, llamacpp_coding
from scripts.tests.shared.paths import CasePaths


class HarnessLauncherTests(unittest.TestCase):
    def test_goose_local_qwen4_writes_provider_plugin_and_hooks(self):
        with CasePaths(__file__).temporary_directory() as folder:
            home = Path(folder) / "goose"
            client = agent_settings.GooseStartupRequestClientSettings(home=home, exe=Path("goose"))
            command, env = coding_clients.prepare_goose(
                "qwen4-35b-a3b-ud-iq4_xs", "http://127.0.0.1:18501/v1", "test-key", context_window=131072, client=client
            )
            self.assertEqual(command, ["goose", "session"])
            self.assertEqual(env["GOOSE_PATH_ROOT"], str(home))
            self.assertEqual(env["GOOSE_PROVIDER"], "openai")
            self.assertEqual(env["GOOSE_MODEL"], "qwen4-35b-a3b-ud-iq4_xs")
            self.assertEqual(env["OPENAI_HOST"], "http://127.0.0.1:18501")
            self.assertEqual(env["OPENAI_BASE_PATH"], "v1/chat/completions")
            self.assertEqual(env["OPENAI_API_KEY"], "test-key")
            self.assertEqual(env["GOOSE_CONTEXT_LIMIT"], "131072")
            config = yaml.safe_load((home / "config" / "config.yaml").read_text(encoding="utf-8"))
            self.assertEqual(config["active_provider"], "openai")
            self.assertEqual(config["providers"]["openai"]["model"], "qwen4-35b-a3b-ud-iq4_xs")
            hooks = json.loads((home / ".agents/plugins/project-guards/hooks/hooks.json").read_text(encoding="utf-8"))
            self.assertEqual(set(hooks["hooks"]), {"UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"})
            action = hooks["hooks"]["PreToolUse"][0]["hooks"][0]
            self.assertEqual(action["on_failure"], "block")
            self.assertIn("--host", action["command"])
            self.assertIn("goose", action["command"])
            self.assertIn("harness/guards/event_guard.mjs", action["command"].replace("\\", "/"))
            self.assertTrue((home / ".agents/plugins/project-guards/plugin.json").is_file())

    def test_goose_nonlocal_route_uses_openrouter_without_session_header(self):
        route = agent_settings.NONLOCAL_CODING_AGENT
        self.assertEqual(route.provider.provider, "openrouter")
        self.assertEqual(route.model, "deepseek/deepseek-v4.1-flash-1214")
        with CasePaths(__file__).temporary_directory() as folder:
            home = Path(folder) / "goose"
            client = agent_settings.GooseStartupRequestClientSettings(home=home, exe=Path("goose"))
            command, env = coding_clients.prepare_goose(
                route.model, route.provider.base_url, "or_test", headers=route.provider.goose_headers(), client=client
            )
            self.assertEqual(command, ["goose", "session"])
            self.assertEqual(env["GOOSE_MODEL"], "deepseek/deepseek-v4.1-flash-1214")
            self.assertEqual(env["OPENAI_HOST"], "https://openrouter.ai")
            self.assertEqual(env["OPENAI_BASE_PATH"], "api/v1/chat/completions")
            headers = env["OPENAI_CUSTOM_HEADERS"]
            self.assertIn("User-Agent=goose", headers)
            self.assertNotIn("x-opencode-session", headers)

    def test_opencode_go_route_adds_a_session_header(self):
        provider = agent_settings.NONLOCAL_PROVIDERS["opencode-go"]
        headers = provider.goose_headers()
        self.assertIn("x-opencode-session", headers)
        self.assertEqual(headers["User-Agent"], "goose")
        self.assertEqual(provider.provider, "opencode-go")

    def test_nonlocal_route_reads_the_key_fallback_name(self):
        route = agent_settings.NONLOCAL_CODING_AGENT
        with mock.patch.dict(os.environ, {"OPENROUTER_KEY": "or_fallback"}, clear=True):
            self.assertEqual(route.api_key(), "or_fallback")

    def test_codex_nonlocal_route_configures_openrouter_and_guard_hooks(self):
        route = agent_settings.NONLOCAL_CODING_AGENT
        with CasePaths(__file__).temporary_directory() as folder:
            home = Path(folder) / "codex"
            client = replace(agent_settings.CODEX_CLIENT, home=home, framework_dir=Path(folder) / "framework")
            with mock.patch.dict(os.environ, {"CODEX_CLI": "codex"}):
                command, env = coding_clients.prepare_codex(
                    route.model,
                    route.provider.base_url,
                    route.provider.key_env,
                    api_key="or_test",
                    provider=route.provider.provider,
                    provider_name=route.provider.label,
                    client=client,
                )
            self.assertEqual(command, ["codex"])
            self.assertEqual(env["CODEX_HOME"], str(home))
            self.assertEqual(env["OPENROUTER_API_KEY"], "or_test")
            config = (home / "config.toml").read_text(encoding="utf-8")
            self.assertIn('model = "deepseek/deepseek-v4.1-flash-1214"', config)
            self.assertIn('model_provider = "openrouter"', config)
            self.assertIn('base_url = "https://openrouter.ai/api/v1"', config)
            self.assertIn('env_key = "OPENROUTER_API_KEY"', config)
            self.assertIn('wire_api = "responses"', config)
            hooks = json.loads((home / "hooks.json").read_text(encoding="utf-8"))
            self.assertEqual(set(hooks["hooks"]), {"UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"})
            action = hooks["hooks"]["PreToolUse"][0]["hooks"][0]
            self.assertIn("--host", action["command"])
            self.assertIn("codex", action["command"])
            self.assertIn("harness/guards/event_guard.mjs", action["command"].replace("\\", "/"))

    def test_codex_prefers_the_managed_catalog_executable(self):
        with CasePaths(__file__).temporary_directory() as folder:
            framework = Path(folder) / "framework"
            framework.mkdir()
            managed = framework / project_cfg.exe_name("codex")
            managed.write_bytes(b"exe")
            client = replace(agent_settings.CODEX_CLIENT, home=Path(folder) / "home", framework_dir=framework)
            self.assertEqual(client.exe, managed)

    def test_paseo_config_routes_providers_and_preserves_explicit_settings(self):
        with CasePaths(__file__).temporary_directory() as folder:
            home = Path(folder) / "paseo"
            home.mkdir()
            (home / "config.json").write_text(
                json.dumps({"daemon": {"relay": {"enabled": False}}, "features": {"dictation": {"enabled": True}}}),
                encoding="utf-8",
            )
            data = json.loads(paseo.write_config(home).read_text(encoding="utf-8"))
            self.assertFalse(data["daemon"]["relay"]["enabled"])
            self.assertTrue(data["features"]["dictation"]["enabled"])
            self.assertFalse(data["features"]["voiceMode"]["enabled"])
            self.assertTrue(data["features"]["webUi"]["enabled"])
            providers = data["agents"]["providers"]
            self.assertIn("paseo_provider", " ".join(providers["goose"]["command"]))
            self.assertEqual(providers["goose"]["models"][0]["id"], "openai/deepseek/deepseek-v4.1-flash-1214")
            self.assertEqual(providers["codex"]["models"][0]["id"], "deepseek/deepseek-v4.1-flash-1214")
            self.assertEqual(providers["opencode"]["models"][0]["id"], "openrouter/deepseek/deepseek-v4.1-flash-1214")
            self.assertEqual(providers["goose"]["env"]["GOOSE_PATH_ROOT"], str(agent_settings.GOOSE_CLIENT.home))
            self.assertFalse(providers["pi"]["enabled"])

    def test_paseo_provider_wrapper_rejects_unknown_harness(self):
        with self.assertRaises(ValueError):
            paseo_provider.provider_command("unknown", [])
        with self.assertRaises(SystemExit) as error:
            paseo_provider.main(["unknown"])
        self.assertEqual(error.exception.code, 2)

    def test_freehand_config_writes_route_hooks_and_isolated_state(self):
        route = agent_settings.NONLOCAL_CODING_AGENT
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            client = replace(
                agent_settings.FREEHAND_CLIENT,
                home=root / "freehand" / "home",
                framework_dir=root / "freehand" / "framework",
            )
            command, env = coding_clients.prepare_freehand(
                route.model, route.provider.base_url, route.provider.key_env, api_key="or_test", client=client
            )
            self.assertEqual(command, [str(client.exe)])
            self.assertEqual(env["FREEHAND_HOME"], str(client.home))
            self.assertEqual(env["APPDATA"], str(client.home.parent / "appdata"))
            self.assertEqual(env["LOCALAPPDATA"], str(client.home.parent / "localappdata"))
            self.assertEqual(env["OPENROUTER_API_KEY"], "or_test")
            config = json.loads((client.home / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(config["provider"], "openai-chat")
            self.assertEqual(config["model"], "deepseek/deepseek-v4.1-flash-1214")
            self.assertEqual(config["api_base"], "https://openrouter.ai/api/v1")
            self.assertEqual(config["api_key_env"], "OPENROUTER_API_KEY")
            self.assertEqual(config["auth"], "api_key")
            self.assertFalse(config["shell_environment_policy"]["ignore_default_excludes"])
            self.assertEqual(config["projects"][str(project_cfg.BASE_DIR)], "trusted")
            hook = config["hooks"]["pre_bash"][-1]
            self.assertIn("harness/guards/freehand_guard.mjs", hook["command"].replace("\\", "/"))
            self.assertEqual(hook["timeout_s"], 15)

    def test_freehand_config_preserves_existing_settings_and_hook_entries(self):
        route = agent_settings.NONLOCAL_CODING_AGENT
        with CasePaths(__file__).temporary_directory() as folder:
            client = replace(
                agent_settings.FREEHAND_CLIENT, home=Path(folder) / "home", framework_dir=Path(folder) / "framework"
            )
            client.home.mkdir(parents=True)
            existing = {
                "theme": "dark",
                "hooks": {
                    "pre_bash": [
                        {"command": "echo user hook", "timeout_s": 5},
                        {"command": "node C:/AI/harness/guards/freehand_guard.mjs"},
                    ],
                    "post_turn": ["echo done"],
                },
            }
            (client.home / "config.json").write_text(json.dumps(existing), encoding="utf-8")
            coding_clients.prepare_freehand(
                route.model, route.provider.base_url, route.provider.key_env, api_key="or_test", client=client
            )
            config = json.loads((client.home / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(config["theme"], "dark")
            pre = config["hooks"]["pre_bash"]
            self.assertEqual(len(pre), 2)
            self.assertEqual(pre[0]["command"], "echo user hook")
            self.assertEqual(config["hooks"]["post_turn"], ["echo done"])

    def test_oppi_local_command_uses_pi_runtime_and_oppi_extension(self):
        with CasePaths(__file__).temporary_directory() as folder:
            client = replace(agent_settings.OPPI_CLIENT, agent_dir=Path(folder) / "agent")
            env = llamacpp_coding.prepare_pi_env(client)
            self.assertEqual(env["AI_PROJECT_ROOT"], str(project_cfg.BASE_DIR))
            self.assertTrue((client.agent_dir / "extensions" / "project-guards.ts").is_file())
            command = llamacpp_coding.pi_command(llamacpp.LlamaConfig(port=54321), client)
            self.assertIn("--extension", command)
            self.assertIn(str(agent_settings.OPPI_EXTENSION), command)
            self.assertEqual(command[command.index("--provider") + 1], "llamacpp")
            models = json.loads((client.agent_dir / "models.json").read_text(encoding="utf-8"))
            self.assertEqual(models["providers"]["llamacpp"]["baseUrl"], "http://127.0.0.1:54321/v1")


if __name__ == "__main__":
    unittest.main()
