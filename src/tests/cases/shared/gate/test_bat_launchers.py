"""Every .bat resolves to a real module and its argparse entry point accepts --help.

The layout check covers which batches run alone instead of through the shared runner.

Modules reached by a bat but not help-smoked, with the reason.
"""

import contextlib
import importlib
import importlib.util
import inspect
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path

from src.config import project_config as project_cfg
from src.review.checks.layout_batch_rules import BATCH_RUNS_ALONE
from src.tools.maintenance import batch_commands

MODULE = re.compile(r"python(?:\.exe)?[\"']?\s+-m\s+([A-Za-z_][\w.]*)", re.IGNORECASE)
RUN_MODULE = re.compile(r'^set\s+"?RUN_MODULE=([A-Za-z_][\w.]*)"?', re.MULTILINE)

SKIP_MODULES = {
    "src.tests.run": "runs through its __main__ block and has no main()",
    "src.download.models.download_models": "delegates argument parsing to download_catalog",
    "src.tools.stage_runner": "takes a module path and forwards the rest of the command",
    "src.launchers.llamacpp.language_practice": "delegates argument parsing to workspace.main",
    "src.launchers.llamacpp.llamacpp_pi": "delegates argument parsing to llamacpp_coding.main",
    "src.launchers.workbench": "runs through its __main__ block and delegates parsing to server.main",
    "src.review": "runs through its __main__ block and owns the repository review gate",
}


def batch_modules(path) -> set[str]:
    """simple batches set RUN_MODULE for the shared runner. Special ones call python -m directly."""
    lines = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.strip().lower().startswith(("rem ", "::")):
            continue
        lines.append(line)
    text = "\n".join(lines)
    return set(MODULE.findall(text)) | set(RUN_MODULE.findall(text))


class BatLaunchers(unittest.TestCase):
    def test_generated_batch_wrappers_match_the_manifest(self):
        self.assertEqual(batch_commands._manifest_issues(), [])

    def test_a_windows_only_batch_has_no_shell_wrapper_and_a_linux_only_batch_no_batch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            windows_only = batch_commands.BatchCommand(
                path="browser/demo", title="Demo", module="src.demo", platforms="windows"
            )
            windows, linux = batch_commands._wrapper_paths(windows_only, root)
            windows.parent.mkdir(parents=True)
            windows.write_bytes(batch_commands._render_windows(windows_only).encode("utf-8"))
            self.assertEqual(batch_commands._wrapper_issues(root, windows_only), [])
            linux.parent.mkdir(parents=True)
            linux.write_text(batch_commands._render_linux(windows_only), encoding="utf-8")
            self.assertEqual(
                batch_commands._wrapper_issues(root, windows_only),
                ["Wrapper for another platform: scripts/linux/browser/demo.sh"],
            )
            linux_only = batch_commands.BatchCommand(
                path="browser/other", title="Other", module="src.other", platforms="linux"
            )
            other_windows, other_linux = batch_commands._wrapper_paths(linux_only, root)
            other_linux.parent.mkdir(parents=True, exist_ok=True)
            other_linux.write_text(batch_commands._render_linux(linux_only), encoding="utf-8")
            self.assertEqual(batch_commands._wrapper_issues(root, linux_only), [])
            other_windows.parent.mkdir(parents=True, exist_ok=True)
            other_windows.write_bytes(batch_commands._render_windows(linux_only).encode("utf-8"))
            self.assertEqual(
                batch_commands._wrapper_issues(root, linux_only),
                ["Wrapper for another platform: scripts/windows/browser/other.bat"],
            )

    def test_every_bat_targets_a_real_module(self):
        batches = sorted(path for root in project_cfg.BATCH_DIRS for path in root.rglob("*.bat"))
        self.assertTrue(batches)
        for path in batches:
            relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
            if relative in BATCH_RUNS_ALONE:
                continue
            modules = batch_modules(path)
            self.assertTrue(modules, f"{relative}: no python -m target")
            for module in modules:
                self.assertIsNotNone(importlib.util.find_spec(module), f"{relative}: missing module {module}")

    def test_both_shared_runners_use_the_single_instance_launch_registry(self):
        for relative in (
            "scripts/windows/_run.bat",
            "scripts/linux/_run.sh",
            "scripts/windows/browser/comfyui/comfyui_bootstrap.bat",
            "src/launchers/workbench/launch.py",
            "src/shared/platform/linux/autostart.py",
        ):
            text = (project_cfg.BASE_DIR / relative).read_text(encoding="utf-8")
            self.assertIn("src.shared.launch_runner", text, f"{relative}: bypasses the launch registry")
            self.assertIn("--identity", text, f"{relative}: has no launch identity")
        for relative in ("scripts/windows/_run.bat", "scripts/linux/_run.sh"):
            text = (project_cfg.BASE_DIR / relative).read_text(encoding="utf-8")
            self.assertIn("uv run --frozen --group dev python", text, f"{relative}: does not bootstrap .venv")

    def test_the_workbench_autostart_module_replaces_old_processes(self):
        from src.tools.maintenance import workbench_autostart

        text = workbench_autostart.systemd_unit(Path("/repo"), Path("/shared/data"))
        self.assertIn("WorkingDirectory=/repo", text)
        self.assertIn("Environment=AI_DATA_DIR=/shared/data", text)
        self.assertIn("KillMode=control-group", text)
        self.assertIn("src.shared.launch_runner", text)
        self.assertIn('--identity "AI Workbench"', text)
        self.assertIn("RestartSec=5", text)
        self.assertIn("Restart=on-failure", text)
        self.assertIn("StartLimitIntervalSec=0", text)
        self.assertIn("--wait-data", text)
        self.assertIn("src.launchers.workbench --no-browser --host 0.0.0.0", text)

    def test_the_workbench_autostart_module_registers_a_hidden_windows_task(self):
        from src.tools.maintenance import workbench_autostart

        args = workbench_autostart.windows_create_args(Path("D:/repo"))
        self.assertEqual(args[:2], ["schtasks", "/create"])
        self.assertIn("onlogon", args)
        command = args[-1]
        self.assertIn("bin/windows/browser/launch_workbench_hidden.vbs", command.replace("\\", "/"))
        self.assertIn("launch_workbench.bat", command)
        self.assertIn("--no-browser --host 0.0.0.0", command)

    def test_windows_workbench_launchers_follow_the_configured_mode(self):
        from src.launchers.workbench import launch
        from src.tools.maintenance import workbench_autostart

        manage = (project_cfg.SCRIPTS_DIR / "windows/manage/manage_workbench_autostart.bat").read_text(encoding="utf-8")
        hidden = (project_cfg.BIN_DIR / "windows/browser/launch_workbench_hidden.vbs").read_text(encoding="utf-8")
        self.assertIn("src.tools.maintenance.workbench_autostart", manage)
        command = workbench_autostart.windows_task_command(Path("D:/repo"))
        self.assertIn("bin/windows/browser/launch_workbench_hidden.vbs", command.replace("\\", "/"))
        self.assertIn("launch_workbench.bat", command)
        self.assertIn("--no-browser --host 0.0.0.0", command)
        self.assertIn("WORKBENCH_HIDDEN_PARENT", hidden)
        self.assertEqual(launch.LOG_FILE.name, "workbench-autostart.log")

    def test_the_framework_update_batch_confirms_the_run_a_person_started(self):
        windows = project_cfg.SCRIPTS_DIR / "windows"
        text = (windows / "update_frameworks.bat").read_text(encoding="utf-8")
        self.assertIn("--yes", text, "a double-clicked update must not wait on the consent prompt")

    def test_argparse_entry_points_accept_help(self):
        for path in sorted(path for root in project_cfg.BATCH_DIRS for path in root.rglob("*.bat")):
            relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
            if relative in BATCH_RUNS_ALONE:
                continue
            for module_name in sorted(batch_modules(path)):
                if module_name in SKIP_MODULES:
                    continue
                module = importlib.import_module(module_name)
                entry = getattr(module, "main", None)
                if not callable(entry):
                    self.assertIn(module_name, SKIP_MODULES, f"{relative}: {module_name} has no main()")
                    continue
                source = inspect.getsource(module)
                if not any(marker in source for marker in ("argparse", "flag_parser(")) or "add_help=False" in source:
                    self.assertIn(module_name, SKIP_MODULES, f"{relative}: {module_name} cannot accept --help")
                    continue
                required = [
                    parameter
                    for parameter in inspect.signature(entry).parameters.values()
                    if parameter.default is inspect.Parameter.empty
                    and parameter.kind in (parameter.POSITIONAL_ONLY, parameter.POSITIONAL_OR_KEYWORD)
                ]
                self.assertEqual(required, [], f"{relative}: {module_name}.main() requires arguments")
                original = sys.argv
                sys.argv = [module_name, "--help"]
                try:
                    with (
                        contextlib.redirect_stdout(io.StringIO()),
                        contextlib.redirect_stderr(io.StringIO()),
                        self.assertRaises(SystemExit) as raised,
                    ):
                        entry()
                finally:
                    sys.argv = original
                self.assertEqual(raised.exception.code, 0, f"{relative}: {module_name} rejected --help")
