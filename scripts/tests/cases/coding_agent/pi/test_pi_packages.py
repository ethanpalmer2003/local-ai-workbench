"""Single-source Pi package inventory and safe add/remove synchronization."""

import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from typing import Any

from scripts.config.coding_agent import clients as coding_clients
from scripts.config.coding_agent.pi import packages
from scripts.download.frameworks import framework_catalog as update_config
from scripts.download.frameworks.coding_agent.pi import packages as manager
from scripts.launchers.llamacpp import llamacpp, llamacpp_coding
from scripts.tests.shared.paths import CasePaths


class PiPackageTests(unittest.TestCase):
    @staticmethod
    def config(entries: list[dict[str, Any]]) -> dict[str, Any]:
        return {"core_package": "pi-core", "extensions": entries, "local_extensions": [], "default_tools": []}

    def test_manifest_drives_loading_flags_environment_and_update_inventory(self):
        config = self.config(
            [
                {"package": "new-lens", "cli_args": ["--quiet-context"], "environment": {"TEST_FLAG": "1"}},
                {"package": "disabled-extension", "enabled": False},
            ]
        )
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            install_dir = root / "install"
            selected = packages.package_paths(config=config, install_dir=install_dir)
            self.assertEqual([path.name for path in selected], ["new-lens"])
            self.assertEqual(packages.cli_args(config=config), ("--quiet-context",))
            self.assertEqual(
                packages.environment(selected, {}, config=config, install_dir=install_dir, state_dir=root / "state"),
                {"TEST_FLAG": "1"},
            )
        tools = update_config.pi_tools(config)
        self.assertEqual([tool.package for tool in tools], ["pi-core", "new-lens", "disabled-extension"])
        self.assertEqual([tool.in_use for tool in tools], [True, True, False])

    def test_removal_plan_keeps_core_and_unrelated_dependencies(self):
        config = self.config([{"package": "new-lens"}])
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            install_dir = root / "install"
            state_file = root / "state/packages.json"
            install_dir.mkdir()
            (install_dir / "package.json").write_text(
                json.dumps({"dependencies": {"pi-core": "1", "old-extension": "1", "unrelated": "1"}}), encoding="utf-8"
            )
            state_file.parent.mkdir()
            state_file.write_text(json.dumps({"managed": ["old-extension", "pi-core"]}), encoding="utf-8")
            self.assertEqual(
                manager.sync_plan(config=config, install_dir=install_dir, state_file=state_file),
                (["new-lens"], ["old-extension"]),
            )
            settings = root / "settings.json"
            settings.write_text(
                json.dumps(
                    {"theme": "dark", "packages": ["npm:old-extension@1", "npm:unrelated", "C:/old/pi-lsp-extension"]}
                ),
                encoding="utf-8",
            )
            packages.sync_settings(
                settings,
                packages.package_paths(config=config, install_dir=install_dir),
                config=config,
                state_file=state_file,
            )
            data = json.loads(settings.read_text())
            self.assertEqual(data["theme"], "dark")
            self.assertEqual(
                data["packages"],
                ["npm:unrelated", packages.package_path("new-lens", install_dir=install_dir).as_posix()],
            )

    def test_duplicate_names_and_path_escape_are_rejected(self):
        for entries in (
            [{"package": "../escape"}],
            [{"package": "same"}, {"package": "same"}],
            [{"package": "pi-core"}],
        ):
            with self.subTest(entries=entries):
                config = self.config(entries)
                with self.assertRaises(ValueError):
                    packages.extensions(config=config)

    def test_sync_preview_never_installs_or_writes_settings(self):
        config = self.config([{"package": "new-lens"}])
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            install_dir = root / "install"
            state_file = root / "state/packages.json"
            calls: list[tuple[object, ...]] = []

            def unexpected(*args: object) -> None:
                calls.append(args)

            with redirect_stdout(io.StringIO()):
                manager.sync(
                    False,
                    config=config,
                    install_dir=install_dir,
                    state_file=state_file,
                    installer=unexpected,
                    remover=unexpected,
                )
            self.assertEqual(calls, [])
            self.assertFalse(state_file.exists())
            self.assertFalse((root / "state/pi/agent/settings.json").exists())

    def test_normal_pi_launcher_has_the_manifest_flags(self):
        with CasePaths(__file__).temporary_directory() as folder:
            client = replace(coding_clients.PI_CLIENT, agent_dir=Path(folder))
            command = llamacpp_coding.pi_command(llamacpp.LlamaConfig(), client)
            for argument in packages.cli_args():
                self.assertIn(argument, command)
            environment = packages.environment(coding_clients.PI_CLIENT.packages, {"PATH": "original"})
            self.assertEqual(environment["PI_LENS_NO_CONTEXT_INJECTION"], "1")

    def test_lens_configuration_is_an_editable_file(self):
        environment = packages.environment(coding_clients.PI_CLIENT.packages, {})
        path = Path(environment["PI_LENS_CONFIG_PATH"])
        self.assertTrue(path.is_relative_to(packages.project_cfg.CONFIG_DIR))
        self.assertEqual(
            json.loads(path.read_text(encoding="utf-8"))["lsp"]["servers"]["pyright"]["extensions"], [".py", ".pyi"]
        )


if __name__ == "__main__":
    unittest.main()
