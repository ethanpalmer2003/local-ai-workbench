"""The handoff bundle ranks the files that ask for judgment and leaves the mechanical findings out."""

import ast
import io
import json
import unittest
import unittest.mock
from collections.abc import Mapping
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path

from scripts.review.tools import handoff
from scripts.tests.shared.paths import CasePaths


def _handler(source: str) -> ast.ExceptHandler:
    tree = ast.parse(source)
    return next(node for node in ast.walk(tree) if isinstance(node, ast.ExceptHandler))


def _workspace(root: Path, files: dict[str, str]) -> Path:
    workspace = root / "workspace"
    for folder in ("scripts", "notes", ".agents"):
        (workspace / folder).mkdir(parents=True, exist_ok=True)
    for relative, text in files.items():
        path = workspace / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return workspace


def _summary(
    validation: Path,
    stages: tuple[tuple[str, str, float], ...] = (("gate", "ok", 55.0),),
    created: str = "2026-11-20T13:31:00",
    total: float = 653.0,
) -> None:
    folder = validation / "20261120-133000"
    folder.mkdir(parents=True, exist_ok=True)
    rows = [{"key": key, "status": status, "seconds": seconds, "fingerprint": "fp"} for key, status, seconds in stages]
    payload = {"title": "validate", "created": created, "total_seconds": total, "stages": rows}
    (folder / "summary.json").write_text(json.dumps(payload), encoding="utf-8")


def _setup(root: Path, files: dict[str, str] | None = None) -> tuple[Path, Path, Path]:
    workspace = _workspace(root, files or {"scripts/module.py": '"""Module."""\n'})
    return workspace, root / "validation", root / "bundles" / "run"


def _run(
    workspace: Path,
    out: Path,
    validation: Path,
    *args: str,
    fingerprints: dict[str, str] | None = None,
    similarity_root: Path | None = None,
) -> tuple[int, str]:
    current = fingerprints if fingerprints is not None else {"gate": "fp", "launchers": "fp", "suite": "fp"}
    similarity = similarity_root or validation / "no-similarity"
    with (
        unittest.mock.patch.object(handoff.project_cfg, "BASE_DIR", workspace),
        unittest.mock.patch.object(handoff.stage_runner, "runs_dir", return_value=validation),
        unittest.mock.patch.object(handoff.stage_runner, "stage_fingerprints", return_value=current),
        unittest.mock.patch.object(handoff, "SIMILARITY_ROOT", similarity),
        redirect_stdout(io.StringIO()) as output,
    ):
        code = handoff.main(["--out", str(out), *args])
    return code, output.getvalue()


def _bundle(
    root: Path,
    files: dict[str, str] | None = None,
    stages: tuple[tuple[str, str, float], ...] = (("gate", "ok", 55.0),),
    *,
    argv: tuple[str, ...] = (),
    fingerprints: dict[str, str] | None = None,
    created: str = "2026-11-20T13:31:00",
    total: float = 653.0,
    write_summary: bool = True,
    similarity_root: Path | None = None,
) -> tuple[int, str, Path]:
    workspace, validation, out = _setup(root, files)
    if write_summary:
        _summary(validation, stages=stages, created=created, total=total)
    code, output = _run(workspace, out, validation, *argv, fingerprints=fingerprints, similarity_root=similarity_root)
    return code, output, out


class HandlerTests(unittest.TestCase):
    def test_a_handler_that_does_nothing_is_silent(self):
        cases = (
            "try:\n    f()\nexcept Exception:\n    pass\n",
            "try:\n    f()\nexcept Exception:\n    return None\n",
            "try:\n    f()\nexcept Exception:\n    return False\n",
            "try:\n    f()\nexcept Exception:\n    continue\n",
            "try:\n    f()\nexcept Exception:\n    raise\n",
            "try:\n    f()\nexcept Exception:\n    print('failed')\n",
            "try:\n    f()\nexcept Exception:\n    return 0\n",
        )
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            validation = root / "validation"
            _summary(validation)
            for index, source in enumerate(cases):
                with self.subTest(source=source):
                    workspace = _workspace(root / f"case{index}", {"scripts/module.py": source})
                    code, _ = _run(workspace, root / f"bundles{index}" / "run", validation)
                    self.assertEqual(code, 0)
                    record = json.loads((root / f"bundles{index}" / "run" / "ast_map.json").read_text())["files"][0]
                    self.assertEqual(bool(record["silent_excepts"]), index < 4)

    def test_a_broad_handler_catches_everything(self):
        self.assertTrue(handoff.broad_except(_handler("try:\n    f()\nexcept:\n    pass\n")))
        self.assertTrue(handoff.broad_except(_handler("try:\n    f()\nexcept Exception:\n    pass\n")))
        self.assertTrue(handoff.broad_except(_handler("try:\n    f()\nexcept (OSError, Exception):\n    pass\n")))
        self.assertFalse(handoff.broad_except(_handler("try:\n    f()\nexcept OSError:\n    pass\n")))

    def test_a_suppress_block_weighs_the_same_as_the_try_form(self):
        source = (
            '"""Module."""\n\n'
            "import contextlib\n\n\n"
            "def quietly() -> None:\n"
            "    with contextlib.suppress(OSError):\n"
            "        open('x')\n"
            "    with contextlib.suppress(Exception):\n"
            "        open('y')\n"
        )
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            workspace, validation, out = _setup(root, {"scripts/module.py": source})
            _summary(validation)
            self.assertEqual(_run(workspace, out, validation)[0], 0)
            record = json.loads((out / "ast_map.json").read_text())["files"][0]
        self.assertEqual(record["silent_excepts"], [7, 9])
        self.assertEqual(record["broad_excepts"], [9])

    def test_async_suppress_is_counted_but_an_empty_suppress_is_not(self):
        source = (
            "import contextlib\n\n"
            "async def quietly() -> None:\n"
            "    async with contextlib.suppress(OSError):\n"
            "        await work()\n\n"
            "def noop() -> None:\n"
            "    with contextlib.suppress():\n"
            "        pass\n"
        )
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            workspace, validation, out = _setup(root, {"scripts/module.py": source})
            _summary(validation)
            self.assertEqual(_run(workspace, out, validation)[0], 0)
            record = json.loads((out / "ast_map.json").read_text())["files"][0]
        self.assertEqual(record["silent_excepts"], [4])
        self.assertEqual(record["broad_excepts"], [])


class FullRunTests(unittest.TestCase):
    def test_a_recorded_run_is_read_with_every_stage_verdict(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            code, output, out = _bundle(root, stages=(("gate", "ok", 55.0), ("launchers", "skipped", 1.0)))
            text = (out / "HANDOFF.md").read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertIn("2026-11-20T13:31:00", text)
        self.assertIn("gate ok, launchers skipped", text)
        self.assertIn("[OK] Handoff:", output)

    def test_an_absent_record_leaves_the_bundle_blocked(self):
        with CasePaths(__file__).temporary_directory() as folder:
            code, output, out = _bundle(Path(folder), write_summary=False)
            self.assertFalse(out.exists())
        self.assertEqual(code, 1)
        self.assertIn("No recorded full validation", output)

    def test_a_failed_stage_blocks_the_bundle_and_is_named(self):
        with CasePaths(__file__).temporary_directory() as folder:
            code, output, out = _bundle(Path(folder), stages=(("gate", "ok", 55.0), ("suite", "failed", 30.0)))
            self.assertFalse(out.exists())
        self.assertEqual(code, 1)
        self.assertIn("failed at suite", output)

    def test_matching_fingerprints_accept_a_run_a_later_commit_followed(self):
        with CasePaths(__file__).temporary_directory() as folder:
            code, _, out = _bundle(
                Path(folder),
                stages=(("gate", "ok", 55.0), ("suite", "ok", 30.0)),
                fingerprints={"gate": "fp", "suite": "fp"},
            )
            self.assertTrue((out / "HANDOFF.md").is_file())
        self.assertEqual(code, 0)

    def test_a_stage_whose_inputs_moved_blocks_the_bundle(self):
        with CasePaths(__file__).temporary_directory() as folder:
            code, output, out = _bundle(
                Path(folder),
                stages=(("gate", "ok", 55.0), ("suite", "ok", 30.0)),
                fingerprints={"gate": "moved", "suite": "fp"},
            )
            self.assertFalse(out.exists())
        self.assertEqual(code, 1)
        self.assertIn("inputs of gate changed", output)
        self.assertIn("skipped", output)

    def test_the_brief_states_the_run_and_every_stage(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            code, _, out = _bundle(root, stages=(("gate", "ok", 55.0), ("launchers", "skipped", 1.0)))
            self.assertEqual(code, 0)
            text = (out / "HANDOFF.md").read_text(encoding="utf-8")
            self.assertIn("2026-11-20T13:31:00", text)
            self.assertIn("gate ok, launchers skipped", text)
            self.assertIn("skipped live stage had no changed source", text)
            code, _, clean = _bundle(root / "clean", stages=(("gate", "ok", 55.0),))
            self.assertEqual(code, 0)
            self.assertNotIn("skipped live stage", (clean / "HANDOFF.md").read_text(encoding="utf-8"))

    def test_the_brief_points_at_the_reviewer_role(self):
        with CasePaths(__file__).temporary_directory() as folder:
            code, _, out = _bundle(Path(folder))
            text = (out / "HANDOFF.md").read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertIn("## The full test behind this bundle", text)
        self.assertIn("REVIEW-REQUEST.md", text)


class BundleTests(unittest.TestCase):
    def test_a_file_record_carries_the_call_shapes_and_the_smells(self):
        source = (
            '"""Module."""\n\n\n'
            "def documented(value: int) -> str:\n"
            '    """Say it."""\n'
            "    return str(value)\n\n\n"
            "def undocumented(value):\n"
            "    try:\n        return int(value)\n"
            "    except Exception:\n        pass\n"
        )
        with CasePaths(__file__).temporary_directory() as folder:
            code, _, out = _bundle(Path(folder), {"scripts/pkg/module.py": source})
            records = json.loads((out / "ast_map.json").read_text(encoding="utf-8"))["files"]
        self.assertEqual(code, 0)
        record = next(item for item in records if item["path"] == "scripts/pkg/module.py")
        self.assertEqual([item["name"] for item in record["functions"]], ["documented", "undocumented"])
        self.assertEqual(record["functions"][0]["signature"], "(value: int) -> str")
        self.assertEqual(record["undocumented"], [record["functions"][1]["line"]])
        self.assertEqual(len(record["silent_excepts"]), 1)
        self.assertEqual(len(record["broad_excepts"]), 1)

    def test_the_brief_names_the_heavy_files_and_leaves_the_gate_alone(self):
        heavy = "try:\n    first()\nexcept Exception:\n    pass\n\ntry:\n    second()\nexcept Exception:\n    pass\n"
        with CasePaths(__file__).temporary_directory() as folder:
            code, _, out = _bundle(
                Path(folder), {"scripts/heavy.py": heavy, "scripts/calm.py": "VALUE = 1\n"}, argv=("--ranked", "1")
            )
            text = (out / "HANDOFF.md").read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertIn("| scripts/heavy.py |", text)
        self.assertNotIn("scripts/calm.py", text)
        self.assertNotIn("Do not spend judgment on them", text)

    def test_a_path_option_narrows_the_index_to_one_subtree(self):
        with CasePaths(__file__).temporary_directory() as folder:
            code, _, out = _bundle(
                Path(folder),
                {"scripts/launchers/a.py": "VALUE = 1\n", "scripts/tools/b.py": "VALUE = 2\n"},
                argv=("--path", "scripts/launchers"),
            )
            records = json.loads((out / "ast_map.json").read_text(encoding="utf-8"))["files"]
        self.assertEqual(code, 0)
        self.assertEqual([record["path"] for record in records], ["scripts/launchers/a.py"])

    def test_a_path_outside_the_workspace_is_refused_before_indexing(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            workspace, validation, out = _setup(root)
            _summary(validation)
            outside = workspace.parent / "outside"
            code, output = _run(workspace, out, validation, "--path", str(outside))
            self.assertFalse(out.exists())
        self.assertEqual(code, 1)
        self.assertIn("must stay inside the workspace", output)

    def test_a_negative_ranked_count_is_rejected(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            handoff.main(["--ranked", "-1"])
        self.assertEqual(raised.exception.code, 2)

    def test_the_brief_rolls_the_weight_up_by_area(self):
        heavy = "try:\n    first()\nexcept OSError:\n    pass\n"
        with CasePaths(__file__).temporary_directory() as folder:
            code, _, out = _bundle(Path(folder), {"scripts/launchers/a.py": heavy, "scripts/tools/b.py": "VALUE = 1\n"})
            text = (out / "HANDOFF.md").read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertIn("| scripts/launchers | 1 | 3 |", text)
        self.assertIn("| scripts/tools | 1 | 0 |", text)

    def _similarity_bundle(
        self,
        root: Path,
        report: Mapping[str, object],
        files: dict[str, str] | None = None,
        manifest: dict[str, str] | None = None,
    ) -> tuple[int, str]:
        root.mkdir(parents=True, exist_ok=True)
        similarity = root / "similarity"
        report_folder = similarity / "1800000000000000000"
        report_folder.mkdir(parents=True)
        (report_folder / "report.json").write_text(json.dumps(report), encoding="utf-8")
        with unittest.mock.patch.object(handoff.staleness, "manifest", return_value=manifest or {}):
            code, output, out = _bundle(root, files, similarity_root=similarity)
        return code, output if code else (out / "HANDOFF.md").read_text(encoding="utf-8")

    def test_evidence_reads_a_live_similarity_report(self):
        files = {"x.py": "def run():\n    pass\n", "y.py": "def run():\n    pass\n"}
        report = {
            "created": datetime.now().isoformat(),
            "threshold": 0.95,
            "findings": [{"a": "x.py :: run", "b": "y.py :: run", "best": 0.99}],
        }
        with CasePaths(__file__).temporary_directory() as folder:
            code, text = self._similarity_bundle(Path(folder), report, files)
        self.assertEqual(code, 0)
        self.assertIn("| x.py :: run | y.py :: run | 0.99 |", text)
        self.assertIn("0 file(s) changed since", text)

    def test_a_pair_naming_a_symbol_the_tree_lost_is_dropped_and_flagged(self):
        files = {"x.py": "def run():\n    pass\n", "y.py": "def run():\n    pass\n"}
        report = {
            "created": datetime.now().isoformat(),
            "threshold": 0.95,
            "findings": [
                {"a": "x.py :: run", "b": "y.py :: run", "best": 0.99},
                {"a": "x.py :: gone", "b": "y.py :: run", "best": 0.98},
            ],
        }
        with CasePaths(__file__).temporary_directory() as folder:
            code, text = self._similarity_bundle(Path(folder), report, files)
        self.assertEqual(code, 0)
        self.assertIn("| x.py :: run | y.py :: run | 0.99 |", text)
        self.assertNotIn("x.py :: gone", text)
        self.assertIn("1 pair(s) name a file or symbol the tree no longer has", text)

    def test_a_clean_screen_is_the_answer_even_with_no_pair(self):
        report = {"created": datetime.now().isoformat(), "threshold": 0.95, "findings": []}
        with CasePaths(__file__).temporary_directory() as folder:
            code, text = self._similarity_bundle(Path(folder), report)
        self.assertEqual(code, 0)
        self.assertIn("No pair cleared the threshold in that run.", text)
        self.assertNotIn("None available", text)

    def test_the_changed_count_reads_the_manifest_the_report_stored(self):
        cases: tuple[tuple[dict[str, str] | None, dict[str, str], int], ...] = (
            ({"a.py": "1"}, {"a.py": "2"}, 1),
            ({"a.py": "2"}, {"a.py": "2"}, 0),
            ({"gone.py": "1"}, {"a.py": "2"}, 1),
            ({}, {"a.py": "2"}, 0),
            (None, {"a.py": "2"}, 0),
        )
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            for index, (sources, manifest, expected) in enumerate(cases):
                with self.subTest(sources=sources):
                    report: dict[str, object] = {
                        "created": datetime.now().isoformat(),
                        "threshold": 0.95,
                        "findings": [],
                    }
                    if sources is not None:
                        report["sources"] = sources
                    code, text = self._similarity_bundle(root / f"case{index}", report, manifest=manifest)
                    self.assertEqual(code, 0)
                    self.assertIn(f"{expected} file(s) changed since", text)

    def test_a_dropped_pair_is_its_own_reason_to_rerun_the_screen(self):
        files = {"x.py": "VALUE = 1\n", "y.py": "VALUE = 2\n"}
        report = {
            "created": datetime.now().isoformat(),
            "threshold": 0.95,
            "findings": [
                {"a": "x.py :: first", "b": "y.py :: run", "best": 0.99},
                {"a": "x.py :: second", "b": "y.py :: run", "best": 0.98},
            ],
        }
        with CasePaths(__file__).temporary_directory() as folder:
            code, text = self._similarity_bundle(Path(folder), report, files)
        self.assertEqual(code, 0)
        self.assertIn("2 pair(s) name a file or symbol the tree no longer has", text)

    def test_evidence_says_so_when_the_opt_in_checks_have_not_run(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            code, _, out = _bundle(root, similarity_root=root / "absent")
            text = (out / "HANDOFF.md").read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertIn("None available", text)

    def test_a_stale_screen_is_flagged(self):
        now = datetime.now().replace(microsecond=0)
        changed_sources = {f"f{index}.py": "1" for index in range(40)}
        changed_manifest = {f"f{index}.py": "2" for index in range(40)}
        cases: tuple[tuple[str, str, dict[str, str], dict[str, str], str | None, str], ...] = (
            ("fresh", now.isoformat(), {}, {}, None, "0 file(s) changed since"),
            (
                "changed",
                now.isoformat(),
                changed_sources,
                changed_manifest,
                "predates 40 changed file(s)",
                "40 file(s) changed since",
            ),
            (
                "old",
                (now - timedelta(days=handoff.STALE_DAYS * 2)).isoformat(),
                {},
                {},
                "days old",
                "0 file(s) changed since",
            ),
        )
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            for name, created, sources, manifest, warning, count in cases:
                with self.subTest(name=name):
                    report = {"created": created, "threshold": 0.95, "sources": sources, "findings": []}
                    code, text = self._similarity_bundle(root / name, report, manifest=manifest)
                    self.assertEqual(code, 0)
                    self.assertIn(count, text)
                    if warning is None:
                        self.assertNotIn("[WARN]", text)
                    else:
                        self.assertIn(warning, text)

    def test_the_request_names_the_files_and_the_gate_it_leaves_alone(self):
        with CasePaths(__file__).temporary_directory() as folder:
            code, _, out = _bundle(Path(folder), {"scripts/launchers/a.py": '"""Launcher."""\n'})
            text = (out / "REVIEW-REQUEST.md").read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertIn("- scripts/launchers/a.py", text)
        self.assertIn("What not to spend the review on", text)
        self.assertIn("a deterministic check already fails on", text)
        self.assertIn("from your own knowledge", text)
        self.assertNotIn("Is any abstraction", text)
        self.assertIn("a library this repository does not have", text)
        self.assertIn("rather than treat it as the whole rubric", text)
        self.assertIn("engineering-balance check", text)
        self.assertIn("leave the decision to the reader", text)

    def test_a_run_writes_the_brief_the_request_and_the_index(self):
        with CasePaths(__file__).temporary_directory() as folder:
            code, _, out = _bundle(Path(folder), {"scripts/pkg/module.py": '"""Module."""\n'})
            self.assertEqual(code, 0)
            self.assertTrue((out / "HANDOFF.md").is_file())
            self.assertTrue((out / "REVIEW-REQUEST.md").is_file())
            index = json.loads((out / "ast_map.json").read_text(encoding="utf-8"))
        self.assertEqual(index["files"][0]["path"], "scripts/pkg/module.py")

    def test_a_run_without_a_full_validation_writes_nothing(self):
        with CasePaths(__file__).temporary_directory() as folder:
            code, _, out = _bundle(Path(folder), write_summary=False)
            self.assertFalse(out.exists())
        self.assertEqual(code, 1)


class RetentionTests(unittest.TestCase):
    def test_a_new_bundle_moves_every_bundle_but_the_newest_two_to_trash(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            workspace, validation, _ = _setup(root)
            _summary(validation)
            bundles = root / "bundles"
            for name in ("1", "2", "3"):
                (bundles / name).mkdir(parents=True)
            moved: list[Path] = []
            with unittest.mock.patch.object(
                handoff.cleanup, "move_to_trash", side_effect=lambda paths, stamp, dry_run: moved.extend(paths)
            ):
                code, output = _run(workspace, bundles / "4", validation)
        self.assertEqual(code, 0)
        self.assertEqual([item.name for item in moved], ["2", "1"])
        self.assertIn("[PRUNE] superseded bundle moved to trash: 2", output)

    def test_a_folder_with_two_bundles_moves_nothing(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            workspace, validation, _ = _setup(root)
            _summary(validation)
            bundles = root / "bundles"
            (bundles / "1").mkdir(parents=True)
            moved: list[Path] = []
            with unittest.mock.patch.object(
                handoff.cleanup, "move_to_trash", side_effect=lambda paths, stamp, dry_run: moved.extend(paths)
            ):
                code, _ = _run(workspace, bundles / "2", validation)
        self.assertEqual(code, 0)
        self.assertEqual(moved, [])

    def test_a_saved_review_is_copied_forward_before_its_bundle_moves(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            workspace, validation, _ = _setup(root)
            _summary(validation)
            bundles = root / "bundles"
            for name in ("1", "2", "3"):
                (bundles / name).mkdir(parents=True)
            (bundles / "1" / "REVIEW.md").write_text("# Findings\n", encoding="utf-8")
            (bundles / "1" / "HANDOFF.md").write_text("# Brief\n", encoding="utf-8")
            moved: list[Path] = []
            with unittest.mock.patch.object(
                handoff.cleanup, "move_to_trash", side_effect=lambda paths, stamp, dry_run: moved.extend(paths)
            ):
                code, _ = _run(workspace, bundles / "4", validation)
            carried = (bundles / "4" / "REVIEW-1.md").read_text(encoding="utf-8")
            carried_brief = (bundles / "4" / "HANDOFF-1.md").exists()
        self.assertEqual(code, 0)
        self.assertEqual([item.name for item in moved], ["2", "1"])
        self.assertEqual(carried, "# Findings\n")
        self.assertFalse(carried_brief)


if __name__ == "__main__":
    unittest.main()
