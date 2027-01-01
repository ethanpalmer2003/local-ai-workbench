"""The post-commit refresh hands every index rebuild to a background run."""

import contextlib
import io
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.config import project_config as project_cfg
from scripts.tools import refresh_index
from scripts.tools.refresh_index import Plan, Step

ROOT = project_cfg.BASE_DIR


def present(name: str) -> str:
    return f"C:/tools/{name}.exe"


def code_plan() -> Plan:
    return Plan(Step("codebase-memory", (("cbm",),)), (("graphify",), ("graphify", "cluster-only")))


class RefreshPlanTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("scripts.tools.refresh_index.qmd_tool", return_value=("bun.exe", "qmd.js"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_code_change_plans_both_indexes(self):
        item = refresh_index.plan(["scripts/tools/refresh_index.py"], ROOT, resolve=present)
        self.assertEqual(len(item.graphify), 3)
        self.assertEqual(item.graphify[1][1:3], ("cluster-only", ROOT.as_posix()))
        self.assertEqual(item.graphify[2][1:4], ("export", "wiki", "--graph"))
        self.assertEqual(item.memory.cwd, ROOT.as_posix())

    def test_docs_only_change_skips_graphify(self):
        item = refresh_index.plan([".agents/rules/CODE-SEARCH.md", "docs/TODO.md"], ROOT, resolve=present)
        self.assertEqual(item.graphify, ())
        self.assertEqual(item.graphify_skip, "no extracted file in this commit")
        self.assertEqual(item.memory.commands, ())
        self.assertEqual(item.memory.skip, "no extracted file in this commit")
        self.assertEqual(len(item.qmd), 2)

    def test_force_plans_everything_on_a_docs_change(self):
        item = refresh_index.plan(["README.md"], ROOT, resolve=present, force=True)
        self.assertTrue(item.memory.commands)
        self.assertEqual(len(item.graphify), 3)
        self.assertEqual(len(item.qmd), 2)

    def test_unknown_change_set_refreshes_everything(self):
        self.assertTrue(refresh_index.needs_graphify([]))
        self.assertFalse(refresh_index.needs_graphify(["README.md"]))
        self.assertTrue(refresh_index.needs_graphify(["README.md", "scripts/x.py"]))

    def test_qmd_commands_update_then_embed(self):
        self.assertEqual(
            refresh_index.qmd_commands("bun.exe", "qmd.js"),
            (("bun.exe", "qmd.js", "update"), ("bun.exe", "qmd.js", "embed")),
        )

    def test_missing_binaries_plan_no_command(self):
        item = refresh_index.plan(["scripts/x.py"], ROOT, resolve=lambda name: "")
        self.assertEqual(item.memory.commands, ())
        self.assertTrue(item.memory.skip.endswith("not installed"))
        self.assertEqual(item.graphify_skip, "graphify not installed")


class RefreshLockTests(unittest.TestCase):
    def test_a_live_lock_is_respected_and_a_stale_one_is_taken(self):
        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder) / "index-refresh.lock"
            self.assertTrue(refresh_index.acquire(lock))
            self.assertFalse(refresh_index.acquire(lock))
            old = time.time() - refresh_index.LOCK_STALE_SECONDS - 60
            os.utime(lock, (old, old))
            self.assertTrue(refresh_index.acquire(lock))

    def _run(self, lock: Path | None, code: int, output: str) -> tuple[str, int]:
        settled = subprocess.CompletedProcess(args=["graphify"], returncode=code, stdout=output, stderr="")
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            result = refresh_index.run_graphify(
                [["graphify", "update"]], ROOT, lock, run=lambda *_args, **_kwargs: settled
            )
        return buffer.getvalue(), result

    def test_the_background_run_reports_and_releases_the_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder) / "index-refresh.lock"
            lock.touch()
            output, code = self._run(lock, 0, "done")
            self.assertEqual(code, 0)
            self.assertFalse(lock.exists())
            self.assertEqual(output.strip(), "[OK] graphify 0.0 s")

    def test_a_failed_background_run_reports_its_exit_code(self):
        output, code = self._run(None, 3, "")
        self.assertEqual(code, 3)
        self.assertIn("exit 3", output)


class RefreshMemoryTests(unittest.TestCase):
    def _run(self, lock: Path | None, code: int, output: str) -> tuple[str, int]:
        settled = subprocess.CompletedProcess(args=["cbm"], returncode=code, stdout=output, stderr="")
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            result = refresh_index.run_memory([["cbm"]], ROOT, lock, run=lambda *_args, **_kwargs: settled)
        return buffer.getvalue(), result

    def test_the_background_run_reports_and_releases_the_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder) / "codebase-memory-refresh.lock"
            lock.touch()
            output, code = self._run(lock, 0, "done")
            self.assertEqual(code, 0)
            self.assertFalse(lock.exists())
            self.assertEqual(output.strip(), "[OK] codebase-memory 0.0 s")

    def test_a_failed_background_run_reports_its_exit_code(self):
        output, code = self._run(None, 3, "")
        self.assertEqual(code, 3)
        self.assertIn("exit 3", output)


class RefreshQmdTests(unittest.TestCase):
    def test_qmd_commands_point_cache_and_bun_at_shared_tooling(self):
        environment = refresh_index._command_environment(("bun", "qmd.js", "update"))
        self.assertEqual(environment["XDG_CACHE_HOME"], str(project_cfg.QMD_CACHE_HOME))
        self.assertEqual(environment["BUN_INSTALL_CACHE_DIR"], str(project_cfg.TOOL_BUN_CACHE_DIR))

    def test_other_indexers_keep_their_inherited_cache_home(self):
        with patch.dict(os.environ, {"XDG_CACHE_HOME": "C:/elsewhere"}):
            environment = refresh_index._command_environment(("graphify", "update"))
        self.assertEqual(environment["XDG_CACHE_HOME"], "C:/elsewhere")

    def _run(self, lock: Path | None, code: int, output: str) -> tuple[str, int]:
        settled = subprocess.CompletedProcess(args=["qmd"], returncode=code, stdout=output, stderr="")
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            result = refresh_index.run_qmd(
                [["bun", "qmd.js", "update"]], ROOT, lock, run=lambda *_args, **_kwargs: settled
            )
        return buffer.getvalue(), result

    def test_the_background_run_reports_and_releases_the_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder) / "qmd-refresh.lock"
            lock.touch()
            output, code = self._run(lock, 0, "done")
            self.assertEqual(code, 0)
            self.assertFalse(lock.exists())
            self.assertEqual(output.strip(), "[OK] qmd 0.0 s")

    def test_a_failed_background_run_reports_its_exit_code(self):
        output, code = self._run(None, 3, "")
        self.assertEqual(code, 3)
        self.assertIn("exit 3", output)


class RefreshReportTests(unittest.TestCase):
    def _line(self, *args) -> str:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            refresh_index.report(*args)
        return buffer.getvalue().strip()

    def test_success_reports_the_step_time(self):
        self.assertEqual(self._line(Step("graphify"), 18.2, 0, ""), "[OK] graphify 18.2 s")

    def test_failure_reports_the_indexer_exit_code_and_its_last_line(self):
        line = self._line(Step("graphify"), 3.0, 3, "fatal: bad graph")
        self.assertEqual(line, "[FAIL] graphify 3.0 s exit 3: fatal: bad graph")

    def test_windows_crash_status_keeps_its_meaning(self):
        line = self._line(Step("codebase-memory"), 1.0, 0xC0000005, "crashed")
        self.assertIn("0xC0000005 (3221225477, access violation)", line)

    def test_skip_names_the_reason(self):
        line = self._line(Step("graphify", skip="graphify not installed"))
        self.assertEqual(line, "[SKIP] graphify: graphify not installed")


class RefreshBackgroundTests(unittest.TestCase):
    def _refresh(self, item: Plan, force: bool = False, **patched) -> tuple[str, int]:
        patched.setdefault("_recently_started", lambda name, root: False)
        patched.setdefault("_record_start", lambda name, root: None)
        buffer = io.StringIO()
        with (
            contextlib.redirect_stdout(buffer),
            patch.multiple(refresh_index, plan=lambda paths, root, force=False: item, **patched),
        ):
            code = refresh_index.refresh(["scripts/x.py"], ROOT, force=force)
        return buffer.getvalue(), code

    def test_a_running_refresh_is_skipped_rather_than_duplicated(self):
        output, code = self._refresh(code_plan(), acquire=lambda lock: False)
        self.assertEqual(code, 0)
        self.assertIn("[SKIP] codebase-memory: a refresh is already running", output)
        self.assertIn("[SKIP] graphify: a refresh is already running", output)

    def test_a_free_lock_starts_both_background_runs(self):
        output, _ = self._refresh(
            code_plan(),
            acquire=lambda lock: True,
            start_memory=lambda root, lock: "memory.log",
            start_graphify=lambda root, lock: "graph.log",
        )
        self.assertIn("[START] background: codebase-memory (memory.log), graphify (graph.log)", output)

    def test_a_recently_started_indexer_is_skipped(self):
        output, _ = self._refresh(
            code_plan(),
            acquire=lambda lock: True,
            start_memory=lambda root, lock: "memory.log",
            start_graphify=lambda root, lock: "graph.log",
            _recently_started=lambda name, root: name == "graphify",
        )
        self.assertIn("[SKIP] graphify: started recently", output)
        self.assertNotIn("graphify (graph.log)", output)
        self.assertIn("codebase-memory (memory.log)", output)

    def test_force_ignores_recent_starts(self):
        output, _ = self._refresh(
            code_plan(),
            force=True,
            acquire=lambda lock: True,
            start_memory=lambda root, lock: "memory.log",
            start_graphify=lambda root, lock: "graph.log",
            _recently_started=lambda name, root: True,
        )
        self.assertIn("[START] background: codebase-memory (memory.log), graphify (graph.log)", output)

    def test_wait_turn_waits_for_the_predecessor_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            locks = {name: Path(folder) / f"{name}.lock" for name in ("codebase-memory", "qmd", "graphify")}
            locks["codebase-memory"].touch()
            threading.Timer(0.3, locks["codebase-memory"].unlink).start()
            started = time.monotonic()
            refresh_index._wait_turn("graphify", ROOT, timeout=5, lock_paths=locks)
            self.assertGreaterEqual(time.monotonic() - started, 0.3)

    def test_a_free_lock_starts_the_qmd_background_run(self):
        item = Plan(Step("codebase-memory", (("cbm",),)), (), "graphify not installed", (("bun", "qmd.js", "update"),))
        output, _ = self._refresh(
            item,
            acquire=lambda lock: True,
            start_memory=lambda root, lock: "memory.log",
            start_qmd=lambda root, lock: "qmd.log",
        )
        self.assertIn("[START] background: codebase-memory (memory.log), qmd (qmd.log)", output)

    def test_a_missing_indexer_is_reported_without_a_background_run(self):
        item = Plan(Step("codebase-memory", skip="codebase-memory-mcp not installed"), (), "graphify not installed")
        output, code = self._refresh(item, acquire=lambda lock: True)
        self.assertEqual(code, 0)
        self.assertIn("[SKIP] codebase-memory: codebase-memory-mcp not installed", output)
        self.assertIn("[SKIP] graphify: graphify not installed", output)
