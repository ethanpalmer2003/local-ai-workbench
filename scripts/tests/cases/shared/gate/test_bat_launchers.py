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
import unittest

from scripts.config import project_config as project_cfg
from scripts.review.checks.layout import BATCH_RUNS_ALONE
from scripts.tools.maintenance import batch_commands

MODULE = re.compile(r"python(?:\.exe)?[\"']?\s+-m\s+([A-Za-z_][\w.]*)", re.IGNORECASE)
RUN_MODULE = re.compile(r'^set\s+"?RUN_MODULE=([A-Za-z_][\w.]*)"?', re.MULTILINE)

SKIP_MODULES = {
    "scripts.tests.run": "runs through its __main__ block and has no main()",
    "scripts.download.models.download_models": "delegates argument parsing to download_catalog",
    "scripts.tools.stage_runner": "takes a module path and forwards the rest of the command",
    "scripts.launchers.llamacpp.language_practice": "delegates argument parsing to workspace.main",
    "scripts.launchers.llamacpp.llamacpp_pi": "delegates argument parsing to llamacpp_coding.main",
    "scripts.launchers.workbench": "runs through its __main__ block and delegates parsing to server.main",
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

    def test_every_bat_targets_a_real_module(self):
        batches = sorted(project_cfg.BAT_DIR.rglob("*.bat"))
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
            "bat/windows/_run.bat",
            "bat/linux/_run.sh",
            "bat/windows/browser/comfyui/comfyui_bootstrap.bat",
            "bat/linux/browser/comfyui/comfyui_bootstrap.sh",
        ):
            text = (project_cfg.BASE_DIR / relative).read_text(encoding="utf-8")
            self.assertIn("scripts.shared.launch_runner", text, f"{relative}: bypasses the launch registry")
            self.assertIn("--identity", text, f"{relative}: has no launch identity")

    def test_the_linux_workbench_autostart_unit_keeps_daemons_alive(self):
        path = project_cfg.BASE_DIR / "bat/linux/manage/manage_workbench_autostart.sh"
        text = path.read_text(encoding="utf-8")
        self.assertIn("KillMode=process", text)
        self.assertIn("RestartSec=5", text)
        self.assertIn("Environment=AI_DATA_DIR=$AI_DATA_DIR", text)
        self.assertIn("ExecStartPre=", text)

    def test_windows_workbench_launchers_follow_the_configured_mode(self):
        launch = (project_cfg.BAT_DIR / "windows/browser/launch_workbench.bat").read_text(encoding="utf-8")
        manage = (project_cfg.BAT_DIR / "windows/manage/manage_workbench_autostart.bat").read_text(encoding="utf-8")
        hidden = (project_cfg.BAT_DIR / "windows/browser/launch_workbench_hidden.vbs").read_text(encoding="utf-8")
        self.assertIn("--no-browser --host 0.0.0.0", manage)
        self.assertIn("launch_workbench_hidden.vbs", manage)
        self.assertIn("--launch-mode", launch)
        self.assertIn("workbench-autostart.log", launch)
        self.assertIn('if /i "%WORKBENCH_MODE%"=="headless" goto launch_hidden', launch)
        self.assertIn('start "AI Workbench" /wait', launch)
        self.assertIn("WORKBENCH_HIDDEN_PARENT", hidden)

    def test_the_framework_update_batch_confirms_the_run_a_person_started(self):
        windows = project_cfg.BAT_DIR / "windows"
        text = (windows / "update_frameworks.bat").read_text(encoding="utf-8")
        self.assertIn("--yes", text, "a double-clicked update must not wait on the consent prompt")

    def test_argparse_entry_points_accept_help(self):
        for path in sorted(project_cfg.BAT_DIR.rglob("*.bat")):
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
