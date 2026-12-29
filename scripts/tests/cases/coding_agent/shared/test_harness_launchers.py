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
from scripts.launchers.coding_agent import opencode, paseo, paseo_provider, pi_web
from scripts.launchers.llamacpp import llamacpp, llamacpp_coding
from scripts.tests.shared.paths import CasePaths


class HarnessLauncherTests(unittest.TestCase):
    def test_freehand_web_resume_patches_source_and_packaged_bundles(self):
        from scripts.config.coding_agent import freehand_patch

        old = freehand_patch.OLD_HANDLER
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            source = root / "src" / "freehand" / "web" / "app.js"
            runtime = root / "desktop" / "runtime" / "freehand" / "_internal" / "freehand" / "web" / "app.js"
            packaged = (
                root
                / "desktop"
                / "dist"
                / "win-unpacked"
                / "resources"
                / "freehand"
                / "_internal"
                / "freehand"
                / "web"
                / "app.js"
            )
            for path in (source, runtime, packaged):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(old, encoding="utf-8")
            self.assertTrue(freehand_patch.ensure_web_resume(root))
            for path in (source, runtime, packaged):
                self.assertIn("function resyncOpenSession()", path.read_text(encoding="utf-8"))
            self.assertTrue(freehand_patch.ensure_web_resume(root))

    def test_freehand_prompt_hook_patches_source_and_packaged_bundles(self):
        from scripts.config.coding_agent import freehand_patch

        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            folders = (
                root / "src" / "freehand",
                root / "desktop" / "runtime" / "freehand" / "_internal" / "freehand",
                root / "desktop" / "dist" / "win-unpacked" / "resources" / "freehand" / "_internal" / "freehand",
            )
            for base in folders:
                (base / "runtime").mkdir(parents=True, exist_ok=True)
                (base / "hooks.py").write_text(
                    "\n".join(
                        (
                            freehand_patch.HOOKS_EVENTS_OLD,
                            "\n\ndef run_status_line_command(spec):\n    pass\n",
                            freehand_patch.HOOKS_ATTACH_OLD,
                        )
                    ),
                    encoding="utf-8",
                )
                (base / "runtime" / "agent.py").write_text(
                    "\n".join(
                        (
                            freehand_patch.AGENT_INIT_OLD,
                            freehand_patch.AGENT_SUBMIT_OLD,
                            freehand_patch.AGENT_SENDING_OLD,
                        )
                    ),
                    encoding="utf-8",
                )
            self.assertTrue(freehand_patch.ensure_prompt_hook(root))
            for base in folders:
                self.assertIn("agent.prompt_hook = prompt", (base / "hooks.py").read_text(encoding="utf-8"))
                self.assertIn(
                    "self.provider.note(reminder)", (base / "runtime" / "agent.py").read_text(encoding="utf-8")
                )
            self.assertTrue(freehand_patch.ensure_prompt_hook(root))

    @staticmethod
    def freehand_client(folder: str) -> agent_settings.FreehandStartupRequestClientSettings:
        client = replace(
            agent_settings.FREEHAND_CLIENT, home=Path(folder) / "home", framework_dir=Path(folder) / "framework"
        )
        client.home.mkdir(parents=True)
        return client

    def prepared_freehand_config(self, folder: str, existing: dict[str, object]) -> dict[str, object]:
        client = self.freehand_client(folder)
        (client.home / "config.json").write_text(json.dumps(existing), encoding="utf-8")
        coding_clients.prepare_freehand(
            agent_settings.NONLOCAL_CODING_AGENT.provider, api_key="test-key", client=client
        )
        return json.loads((client.home / "config.json").read_text(encoding="utf-8"))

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
            self.assertNotIn("GOOSE_AUTO_COMPACT_THRESHOLD", env)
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

    def test_every_coding_agent_keeps_state_under_the_coding_agent_root(self):
        root = project_cfg.FRAMEWORK_STATE_DIR / "coding_agent"
        keys = [key for key in project_cfg.COMPONENTS if key.startswith("coding_agent/")]
        for key in keys:
            expected = root / key.removeprefix("coding_agent/")
            self.assertEqual(project_cfg.component(key).state_dir, expected, key)
        self.assertTrue(project_cfg.OPENCODE_RUNTIME_DIR.is_relative_to(root))

    def test_default_harness_routes_are_oppi_local_and_freehand_nonlocal(self):
        self.assertEqual(agent_settings.DEFAULT_LOCAL_HARNESS, "oppi")
        self.assertEqual(agent_settings.DEFAULT_NONLOCAL_HARNESS, "freehand")

    def test_goose_desktop_uses_portable_app_and_same_config(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            framework = root / "goose"
            desktop = framework / "desktop" / "dist-windows"
            desktop.mkdir(parents=True)
            executable = desktop / project_cfg.exe_name("Goose")
            executable.write_bytes(b"exe")
            client = agent_settings.GooseStartupRequestClientSettings(
                home=root / "home", exe=framework / project_cfg.exe_name("goose")
            )
            command, env = coding_clients.prepare_goose(
                "qwen4-35b-a3b-ud-iq4_xs", "http://127.0.0.1:18501/v1", "test-key", client=client, desktop=True
            )
            self.assertEqual(command, [str(executable)])
            self.assertEqual(env["GOOSE_PATH_ROOT"], str(client.home))
            self.assertEqual(env["APPDATA"], str(client.home / "desktop" / "roaming"))
            self.assertEqual(env["LOCALAPPDATA"], str(client.home / "desktop" / "local"))
            self.assertEqual(env["TEMP"], str(client.home / "desktop" / "temp"))
            self.assertEqual(env["GOOSE_PROVIDER"], "openai")
            config = yaml.safe_load((client.home / "config" / "config.yaml").read_text(encoding="utf-8"))
            self.assertEqual(config["active_provider"], "openai")

    def test_goose_nonlocal_route_uses_active_provider_without_session_header(self):
        route = agent_settings.NONLOCAL_CODING_AGENT
        host, base_path = coding_clients._host_for_url(route.provider.base_url)
        with CasePaths(__file__).temporary_directory() as folder:
            home = Path(folder) / "goose"
            client = agent_settings.GooseStartupRequestClientSettings(home=home, exe=Path("goose"))
            command, env = coding_clients.prepare_goose(
                route.model,
                route.provider.base_url,
                "test-key",
                headers=route.provider.goose_headers(),
                context_window=agent_settings.NONLOCAL_CONTEXT_WINDOW,
                client=client,
                nonlocal_route=True,
            )
            self.assertEqual(command, ["goose", "session"])
            self.assertEqual(env["GOOSE_MODEL"], route.model)
            self.assertEqual(env["OPENAI_HOST"], host)
            self.assertEqual(env["OPENAI_BASE_PATH"], base_path)
            headers = env["OPENAI_CUSTOM_HEADERS"]
            self.assertIn("User-Agent=goose", headers)
            self.assertNotIn("x-opencode-session", headers)
            self.assertEqual(env["GOOSE_CONTEXT_LIMIT"], "1000000")
            self.assertEqual(env["GOOSE_AUTO_COMPACT_THRESHOLD"], "0.5")

    def test_nonlocal_compaction_uses_the_model_context_window(self):
        self.assertEqual(agent_settings.NONLOCAL_CONTEXT_WINDOW, 1_000_000)
        self.assertEqual(agent_settings.NONLOCAL_COMPACTION_LIMIT, 500_000)
        for provider in agent_settings.NONLOCAL_PROVIDERS.values():
            self.assertEqual(provider.context_window, 1_000_000)

    def test_default_route_is_the_selected_provider_and_commandcode_is_an_option(self):
        route = agent_settings.NONLOCAL_CODING_AGENT
        self.assertIs(route.provider, agent_settings.NONLOCAL_PROVIDERS[agent_settings.NONLOCAL_PROVIDER])
        self.assertEqual(route.provider.key_env, route.provider.key_envs[0])
        self.assertEqual(route.model, route.provider.model)
        self.assertEqual(route.label, route.provider.model_label)
        self.assertIn("commandcode", agent_settings.NONLOCAL_PROVIDERS)

    def test_opencode_go_route_adds_a_session_header(self):
        provider = agent_settings.NONLOCAL_PROVIDERS["opencode-go"]
        headers = provider.goose_headers()
        self.assertIn("x-opencode-session", headers)
        self.assertEqual(headers["User-Agent"], "goose")
        self.assertEqual(provider.provider, "opencode-go")

    def test_nonlocal_route_reads_the_provider_key_and_fallback(self):
        route = agent_settings.NONLOCAL_CODING_AGENT
        provider = route.provider
        with mock.patch.dict(os.environ, {provider.key_env: "primary"}, clear=True):
            self.assertEqual(route.api_key(), "primary")
        if len(provider.key_envs) > 1:
            with mock.patch.dict(os.environ, {provider.key_envs[1]: "fallback"}, clear=True):
                self.assertEqual(route.api_key(), "fallback")

    def test_codex_nonlocal_route_configures_active_provider_and_guard_hooks(self):
        route = agent_settings.NONLOCAL_CODING_AGENT
        with CasePaths(__file__).temporary_directory() as folder:
            home = Path(folder) / "codex"
            client = replace(agent_settings.CODEX_CLIENT, home=home, framework_dir=Path(folder) / "framework")
            with mock.patch.dict(os.environ, {"CODEX_CLI": "codex"}):
                command, env = coding_clients.prepare_codex(
                    route.model,
                    route.provider.base_url,
                    route.provider.key_env,
                    api_key="test-key",
                    provider=route.provider.provider,
                    provider_name=route.provider.label,
                    client=client,
                )
            self.assertEqual(command, ["codex"])
            self.assertEqual(env["CODEX_HOME"], str(home))
            self.assertEqual(env[route.provider.key_env], "test-key")
            config = (home / "config.toml").read_text(encoding="utf-8")
            self.assertIn(f'model = "{route.model}"', config)
            self.assertIn(f'model_provider = "{route.provider.provider}"', config)
            self.assertIn(f'base_url = "{route.provider.base_url}"', config)
            self.assertIn(f'env_key = "{route.provider.key_env}"', config)
            self.assertIn('wire_api = "responses"', config)
            self.assertIn(f"model_context_window = {agent_settings.NONLOCAL_CONTEXT_WINDOW}", config)
            self.assertIn(f"model_auto_compact_token_limit = {agent_settings.NONLOCAL_COMPACTION_LIMIT}", config)
            hooks = json.loads((home / "hooks.json").read_text(encoding="utf-8"))
            self.assertEqual(set(hooks["hooks"]), {"UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"})
            action = hooks["hooks"]["PreToolUse"][0]["hooks"][0]
            self.assertIn("--host", action["command"])
            self.assertIn("codex", action["command"])
            self.assertIn("harness/guards/event_guard.mjs", action["command"].replace("\\", "/"))

    def test_hook_commands_quote_only_arguments_with_whitespace(self):
        command = coding_clients._command_text(
            ["C:/Tools/node.exe", "--host", "codex", "C:/has spaces/event_guard.mjs"]
        )
        self.assertEqual(command, 'C:/Tools/node.exe --host codex "C:/has spaces/event_guard.mjs"')
        self.assertFalse(command.startswith('"'))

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
            data = json.loads(paseo._write_config(home).read_text(encoding="utf-8"))
            self.assertFalse(data["daemon"]["relay"]["enabled"])
            self.assertTrue(data["features"]["dictation"]["enabled"])
            self.assertFalse(data["features"]["voiceMode"]["enabled"])
            self.assertTrue(data["features"]["webUi"]["enabled"])
            providers = data["agents"]["providers"]
            route = agent_settings.NONLOCAL_CODING_AGENT
            self.assertIn("paseo_provider", " ".join(providers["goose"]["command"]))
            self.assertEqual(providers["goose"]["models"][0]["id"], f"openai/{route.model}")
            self.assertEqual(providers["codex"]["models"][0]["id"], route.model)
            self.assertEqual(providers["opencode"]["models"][0]["id"], route.opencode_model)
            self.assertEqual(providers["goose"]["env"]["GOOSE_PATH_ROOT"], str(agent_settings.GOOSE_CLIENT.home))
            self.assertFalse(providers["pi"]["enabled"])

    def test_paseo_provider_wrapper_rejects_unknown_harness(self):
        with self.assertRaises(ValueError):
            paseo_provider._provider_command("unknown", [])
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
                route.provider,
                api_key="test-key",
                providers=tuple(agent_settings.NONLOCAL_PROVIDERS.values()),
                client=client,
            )
            self.assertEqual(command, [str(client.exe)])
            self.assertEqual(env["FREEHAND_HOME"], str(client.home))
            self.assertEqual(env["APPDATA"], str(client.home.parent / "appdata"))
            self.assertEqual(env["LOCALAPPDATA"], str(client.home.parent / "localappdata"))
            self.assertEqual(env[route.provider.key_env], "test-key")
            config = json.loads((client.home / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(config["provider"], "openai-chat")
            self.assertEqual(config["model"], route.model)
            self.assertEqual(config["api_base"], route.provider.base_url)
            self.assertEqual(config["api_key_env"], route.provider.key_env)
            self.assertEqual(config["auth"], "api_key")
            cid = route.provider.provider
            self.assertEqual(config["active_connection"], cid)
            for provider in agent_settings.NONLOCAL_PROVIDERS.values():
                connection = config["connections"][provider.provider]
                self.assertEqual(connection["name"], provider.label)
                self.assertEqual(connection["config"]["model"], provider.model)
                self.assertEqual(connection["config"]["api_base"], provider.base_url)
                self.assertEqual(connection["config"]["api_key_env"], provider.key_env)
            self.assertFalse(config["shell_environment_policy"]["ignore_default_excludes"])
            self.assertEqual(config["projects"][str(project_cfg.BASE_DIR)], "trusted")
            hook = config["hooks"]["pre_bash"][-1]
            self.assertIn("harness/guards/freehand_guard.mjs", hook["command"].replace("\\", "/"))
            self.assertEqual(hook["timeout_s"], 15)
            prompt = config["hooks"]["prompt"][-1]
            self.assertIn("harness/guards/freehand_guard.mjs", prompt["command"].replace("\\", "/"))
            self.assertEqual(prompt["timeout_s"], 15)
            auth = json.loads((client.home / "auth.json").read_text(encoding="utf-8"))
            self.assertEqual(auth["api_keys"][route.provider.key_env], "test-key")
            self.assertEqual(config["context_window"], 1_000_000)
            self.assertTrue(config["compaction"]["enabled"])
            self.assertEqual(config["compaction"]["threshold_tokens"], 500_000)
            self.assertEqual(config["compaction"]["threshold_tokens"], agent_settings.NONLOCAL_COMPACTION_LIMIT)

    def test_freehand_config_preserves_other_connections_and_switches_default(self):
        route = agent_settings.NONLOCAL_CODING_AGENT
        old_config = {
            "provider": "openai-chat",
            "model": "old/model",
            "api_base": "https://old.example/v1",
            "api_key_env": "OLD_KEY",
            "auth": "api_key",
        }
        existing = {
            "provider": old_config["provider"],
            "model": old_config["model"],
            "api_base": old_config["api_base"],
            "api_key_env": old_config["api_key_env"],
            "auth": old_config["auth"],
            "connections": {"old": {"name": "Old route", "config": old_config}},
            "active_connection": "old",
        }
        with CasePaths(__file__).temporary_directory() as folder:
            config = self.prepared_freehand_config(folder, existing)
            self.assertEqual(config["connections"]["old"]["name"], "Old route")
            self.assertEqual(config["connections"]["old"]["config"]["model"], old_config["model"])
            self.assertEqual(config["active_connection"], route.provider.provider)
            self.assertEqual(config["connections"][route.provider.provider]["name"], route.provider.label)
            self.assertEqual(config["model"], route.model)

    def test_freehand_config_preserves_existing_settings_and_hook_entries(self):
        existing = {
            "theme": "dark",
            "hooks": {
                "pre_bash": [
                    {"command": "echo user hook", "timeout_s": 5},
                    {"command": "node C:/AI/harness/guards/freehand_guard.mjs"},
                ],
                "prompt": ["echo user prompt"],
                "post_turn": ["echo done"],
            },
        }
        with CasePaths(__file__).temporary_directory() as folder:
            config = self.prepared_freehand_config(folder, existing)
            self.assertEqual(config["theme"], "dark")
            pre = config["hooks"]["pre_bash"]
            self.assertEqual(len(pre), 2)
            self.assertEqual(pre[0]["command"], "echo user hook")
            prompt = config["hooks"]["prompt"]
            self.assertEqual(len(prompt), 2)
            self.assertEqual(prompt[0], "echo user prompt")
            self.assertEqual(config["hooks"]["post_turn"], ["echo done"])

    def test_freehand_local_route_clears_compaction_threshold(self):
        with CasePaths(__file__).temporary_directory() as folder:
            client = self.freehand_client(folder)
            (client.home / "config.json").write_text(
                json.dumps({"context_window": 1_000_000, "compaction": {"enabled": True, "threshold_tokens": 500_000}}),
                encoding="utf-8",
            )
            local = replace(agent_settings.NONLOCAL_CODING_AGENT.provider, provider="strata")
            coding_clients.write_freehand_config(local, client=client)
            config = json.loads((client.home / "config.json").read_text(encoding="utf-8"))
            self.assertNotIn("context_window", config)
            self.assertFalse(config["compaction"]["enabled"])
            self.assertNotIn("threshold_tokens", config["compaction"])

    def test_opencode_config_adds_custom_provider_and_active_model(self):
        route = agent_settings.NONLOCAL_CODING_AGENT
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            config_dir = root / "config" / "opencode"
            config_dir.mkdir(parents=True)
            (config_dir / "opencode.jsonc").write_text(
                '// comment\n{\n  "$schema": "https://opencode.ai/config.json",\n'
                '  "plugins": ["C:/AI/harness/opencode/guards"],\n'
                '  "provider": {"mock": {"name": "Mock"}},\n}\n',
                encoding="utf-8",
            )
            path = opencode.write_provider_config(root=root)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["plugins"], ["C:/AI/harness/opencode/guards"])
            self.assertEqual(data["provider"]["mock"]["name"], "Mock")
            self.assertEqual(data["model"], route.opencode_model)
            for provider in agent_settings.NONLOCAL_PROVIDERS.values():
                if provider.provider in opencode.BUILTIN_PROVIDERS:
                    continue
                entry = data["provider"][provider.provider]
                self.assertEqual(entry["options"]["baseURL"], provider.base_url)
                self.assertEqual(entry["options"]["apiKey"], "{env:" + provider.key_env + "}")
                self.assertIn(provider.model, entry["models"])
                self.assertEqual(entry["models"][provider.model]["limit"]["context"], 1_000_000)
            self.assertEqual(data["compaction"], {"buffer": "50%"})
            self.assertIn("instructions", data)
            self.assertEqual(data["permissions"][0]["action"], "external_directory")

    def test_opencode_config_can_activate_the_local_strata_provider(self):
        local = agent_settings.NonlocalProviderSettings(
            provider="strata",
            label="Local Qwen4",
            base_url="http://127.0.0.1:18501/v1",
            key_envs=("STRATA_API_KEY",),
            model="qwen4",
            model_label="Qwen4",
        )
        with CasePaths(__file__).temporary_directory() as folder:
            config_dir = Path(folder) / "config" / "opencode"
            config_dir.mkdir(parents=True)
            (config_dir / "opencode.jsonc").write_text(json.dumps({"compaction": {"buffer": "50%"}}), encoding="utf-8")
            path = opencode.write_provider_config(local, root=Path(folder))
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["model"], "strata/qwen4")
            self.assertEqual(data["provider"]["strata"]["options"]["baseURL"], "http://127.0.0.1:18501/v1")
            self.assertEqual(data["provider"]["strata"]["options"]["apiKey"], "{env:STRATA_API_KEY}")
            self.assertIn("qwen4", data["provider"]["strata"]["models"])
            self.assertNotIn("compaction", data)

    def test_pi_provider_writes_env_key_reference_and_command(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            client = replace(agent_settings.PI_CLIENT, agent_dir=root / "agent")
            command = coding_clients.write_pi_provider(
                client,
                "commandcode",
                "https://api.commandcode.ai/provider/v1",
                "COMMANDCODE_KEY",
                "deepseek/deepseek-v4.1-flash",
                "DeepSeek V4.1 Flash",
            )
            models = json.loads((client.agent_dir / "models.json").read_text(encoding="utf-8"))
            provider = models["providers"]["commandcode"]
            self.assertEqual(provider["apiKey"], "${COMMANDCODE_KEY}")
            self.assertEqual(provider["models"][0]["contextWindow"], 1_000_000)
            self.assertEqual(provider["baseUrl"], "https://api.commandcode.ai/provider/v1")
            self.assertEqual(command[command.index("--provider") + 1], "commandcode")
            self.assertEqual(command[-1], "deepseek/deepseek-v4.1-flash")
            settings = json.loads((client.agent_dir / "settings.json").read_text(encoding="utf-8"))
            override = settings["compaction"]["modelOverrides"]["commandcode/deepseek/deepseek-v4.1-flash"]
            self.assertEqual(override["reserveTokens"], 500_000)
            self.assertEqual(
                override["reserveTokens"],
                agent_settings.NONLOCAL_CONTEXT_WINDOW - agent_settings.NONLOCAL_COMPACTION_LIMIT,
            )

    def test_pi_web_prepare_sets_defaults_and_bun_runtime(self):
        route = agent_settings.NONLOCAL_CODING_AGENT
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            client = replace(agent_settings.PI_CLIENT, agent_dir=root / "agent")
            seed = root / "seed"
            seed.mkdir()
            env = pi_web.prepare("pi", route.provider, "test-key", client=client, seed_dir=seed, data_dir=root / "data")
            settings = json.loads((client.agent_dir / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(settings["defaultProvider"], route.provider.provider)
            self.assertEqual(settings["defaultModel"], route.model)
            models = json.loads((client.agent_dir / "models.json").read_text(encoding="utf-8"))
            self.assertEqual(
                models["providers"][route.provider.provider]["apiKey"], "${" + route.provider.key_env + "}"
            )
            self.assertEqual(env["PI_WEB_PORT"], str(pi_web.WEB_PORTS["pi"]))
            self.assertEqual(env["PI_WEB_RUNTIME"], "bun")
            self.assertEqual(env[route.provider.key_env], "test-key")
            self.assertEqual(env["XDG_CONFIG_HOME"], str(root / "config"))
            self.assertEqual(env["XDG_CACHE_HOME"], str(root / "cache"))
            self.assertEqual(pi_web.route("pi", client=client), "nonlocal")

    def test_opencode_active_route_reads_local_and_nonlocal_model(self):
        route = agent_settings.NONLOCAL_CODING_AGENT
        local = agent_settings.NonlocalProviderSettings(
            provider="strata",
            label="Local Qwen4",
            base_url="http://127.0.0.1:18501/v1",
            key_envs=("STRATA_API_KEY",),
            model="qwen4",
            model_label="Qwen4",
        )
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            opencode.write_provider_config(route.provider, root=root)
            self.assertEqual(opencode.active_route(root=root), "nonlocal")
            opencode.write_provider_config(local, root=root)
            self.assertEqual(opencode.active_route(root=root), "local")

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
