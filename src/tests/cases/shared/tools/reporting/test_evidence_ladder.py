"""Evidence ladder rungs, supersession rules, artifact extraction and page rendering."""

import json
import tempfile
import unittest
from pathlib import Path

from src.benchmarks.shared import evidence
from src.config.shared import contexts
from src.config.shared.evidence_ladder import ORDER, RANK, Rung, rung_for
from src.tools.reporting import evidence_ladder as page

RUN_THREE = "1000000000000000003"
RUN_TWO = "1000000000000000002"
RUN_ONE = "1000000000000000001"


def record(engine, model, rung, *, passed=True, day="2026-12-01", run_id=RUN_ONE, kind="bug-hunt", detail=""):
    return evidence.Evidence(engine, model, kind, rung, passed, day, run_id, None, "unreviewed", detail, "source")


class RungTests(unittest.TestCase):
    def test_the_ladder_is_ordered_from_serve_to_task(self):
        self.assertEqual(
            [rung.value for rung in ORDER], ["serve", "screen-32k", "context-128k", "coding-benchmark", "task"]
        )
        self.assertEqual(sorted(RANK, key=RANK.__getitem__), list(ORDER))

    def test_rung_for_reads_kind_and_context_tier(self):
        self.assertIs(rung_for("serve"), Rung.SERVE)
        self.assertIs(rung_for("screen", contexts.QUICK), Rung.SCREEN)
        self.assertIs(rung_for("context", contexts.REPO_LIGHT), Rung.CONTEXT)
        self.assertIs(rung_for("context", contexts.REPO_HEAVY), Rung.CONTEXT)
        self.assertIs(rung_for("coding-agent", contexts.QUICK), Rung.CODING)
        self.assertIs(rung_for("bug-hunt", contexts.REPO_LIGHT), Rung.TASK)
        self.assertIs(rung_for("feature-impl", contexts.REPO_LIGHT), Rung.TASK)

    def test_a_task_outranks_a_context_run(self):
        self.assertGreater(
            RANK[rung_for("bug-hunt", contexts.REPO_LIGHT)], RANK[rung_for("context", contexts.REPO_LIGHT)]
        )


class SupersessionTests(unittest.TestCase):
    def test_a_bug_hunt_pass_supersedes_a_context_and_screen_pass_on_the_same_stack(self):
        records = [
            record("llama.cpp", "qwen", Rung.SCREEN, run_id=RUN_ONE),
            record("llama.cpp", "qwen", Rung.CONTEXT, day="2026-12-02", run_id=RUN_TWO),
            record("llama.cpp", "qwen", Rung.TASK, day="2026-12-03", run_id=RUN_THREE),
        ]
        [resolved] = evidence.resolve(records)
        assert resolved.current is not None
        self.assertEqual(resolved.current.run_id, RUN_THREE)
        self.assertEqual({old.rung for old in resolved.superseded}, {Rung.SCREEN, Rung.CONTEXT})

    def test_a_failed_higher_rung_never_supersedes_a_pass(self):
        records = [
            record("llama.cpp", "qwen", Rung.CONTEXT, run_id=RUN_ONE),
            record("llama.cpp", "qwen", Rung.TASK, passed=False, day="2026-12-02", run_id=RUN_TWO),
        ]
        [resolved] = evidence.resolve(records)
        assert resolved.current is not None
        self.assertEqual(resolved.current.run_id, RUN_ONE)
        self.assertEqual([item.run_id for item in resolved.failed], [RUN_TWO])

    def test_a_newer_lower_rung_does_not_replace_a_task_pass(self):
        records = [
            record("llama.cpp", "qwen", Rung.TASK, day="2026-12-01", run_id=RUN_ONE),
            record("llama.cpp", "qwen", Rung.SCREEN, day="2026-12-20", run_id=RUN_TWO),
        ]
        [resolved] = evidence.resolve(records)
        assert resolved.current is not None
        self.assertIs(resolved.current.rung, Rung.TASK)
        self.assertEqual([old.run_id for old in resolved.superseded], [RUN_TWO])

    def test_a_newer_pass_at_the_same_rung_supersedes_the_older_one(self):
        records = [
            record("llama.cpp", "qwen", Rung.SCREEN, day="2026-12-01", run_id=RUN_ONE),
            record("llama.cpp", "qwen", Rung.SCREEN, day="2026-12-02", run_id=RUN_TWO),
        ]
        [resolved] = evidence.resolve(records)
        assert resolved.current is not None
        self.assertEqual(resolved.current.run_id, RUN_TWO)
        self.assertEqual([old.run_id for old in resolved.superseded], [RUN_ONE])

    def test_another_engine_or_model_is_a_different_stack(self):
        records = [
            record("llama.cpp", "qwen", Rung.TASK, run_id=RUN_ONE),
            record("Strata", "qwen", Rung.SCREEN, run_id=RUN_TWO),
            record("llama.cpp", "other", Rung.SCREEN, run_id=RUN_THREE),
        ]
        resolved = {item.stack: item for item in evidence.resolve(records)}
        strata = resolved[("Strata", "qwen")]
        llama = resolved[("llama.cpp", "other")]
        assert strata.current is not None
        assert llama.current is not None
        self.assertEqual(strata.current.run_id, RUN_TWO)
        self.assertEqual(llama.current.run_id, RUN_THREE)
        self.assertEqual(resolved[("Strata", "qwen")].superseded, ())

    def test_engine_cells_report_the_highest_current_rung_and_every_superseded_pass(self):
        records = [
            record("llama.cpp", "qwen", Rung.SCREEN, day="2026-12-01", run_id=RUN_ONE),
            record("llama.cpp", "qwen", Rung.TASK, day="2026-12-03", run_id=RUN_THREE),
            record("llama.cpp", "other", Rung.CONTEXT, day="2026-12-02", run_id=RUN_TWO),
            record("Strata", "qwen", Rung.CONTEXT, day="2026-12-02", run_id=RUN_TWO),
        ]
        cells = evidence._ladder_cells(records)
        self.assertEqual(cells["llama.cpp"], "task 2026-12-03 (supersedes screen-32k)")
        self.assertEqual(cells["Strata"], "context-128k 2026-12-02")

    def test_canonical_names_strip_a_model_shard_and_map_engine_aliases(self):
        self.assertEqual(evidence._canonical_model("C:/models/Qwen-00001-of-00002.gguf"), "Qwen.gguf")
        self.assertEqual(evidence._canonical_engine("llamacpp"), "llama.cpp")
        self.assertIsNone(evidence._canonical_engine("endpoint"))


class CollectionTests(unittest.TestCase):
    def _write(self, root: Path, relative: str, payload: object) -> Path:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_a_bug_hunt_report_becomes_a_task_record_with_its_engine_option(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            relative = "bug_hunt/runner/unreviewed/2026-12-21/1797880834989400000/artifacts/report.json"
            self._write(
                root,
                relative,
                {
                    "name": "bug_hunt/staleness-large",
                    "category": "bug-hunt",
                    "settings": {
                        "bug": "staleness-large",
                        "model": "Muse-Glimmer-1.5-30B-UD-IQ3_XXS",
                        "engine": "llamacpp",
                        "context_window": 131072,
                    },
                    "results": [{"bug": "staleness-large", "fixed": True, "seconds": 160.9}],
                },
            )
            changed = relative.replace("artifacts/report.json", "artifacts/changed/copy/report.json")
            self._write(root, changed, {"category": "bug-hunt", "results": [{"fixed": True}]})
            [item] = evidence.collect(root)
            self.assertEqual(item.engine, "llama.cpp")
            self.assertEqual(item.model, "Muse-Glimmer-1.5-30B-UD-IQ3_XXS")
            self.assertIs(item.rung, Rung.TASK)
            self.assertTrue(item.passed)
            self.assertEqual(item.context_window, 131072)
            self.assertIn("staleness-large fixed in 160.9 s", item.detail)

    def test_a_retest_report_becomes_serve_records_and_skips_the_shared_lemonade_key(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self._write(
                root,
                "inference_engines/retest/broken/2026-12-25/1798226745848944500/report.json",
                {
                    "set": "broken",
                    "results": [
                        {"key": "loom", "label": "Loom", "status": "passed"},
                        {"key": "lemonade-kobold", "label": "Lemonade and KoboldCpp", "status": "passed"},
                    ],
                },
            )
            [item] = evidence.collect(root)
            self.assertEqual(item.engine, "Loom")
            self.assertIsNone(item.model)
            self.assertIs(item.rung, Rung.SERVE)
            self.assertTrue(item.passed)

    def test_a_coding_agent_results_file_becomes_one_record_per_backend_and_model(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            base = (
                "coding_agent/shared/benchmark_agents/windows-16gb/unreviewed/2026-12-12/1797097205537388500/artifacts"
            )
            self._write(
                root,
                f"{base}/report.json",
                {"name": "coding_agent/shared/benchmark_agents", "category": "coding-agent", "settings": {}},
            )
            self._write(
                root,
                f"{base}/results.json",
                {
                    "backends": [{"backend": "strata", "effective_context": 32768}],
                    "results": [
                        {
                            "task": "a",
                            "backend": "strata",
                            "model": "qwen",
                            "passed": True,
                            "decode_tokens_per_second": 100.0,
                        },
                        {
                            "task": "b",
                            "backend": "strata",
                            "model": "qwen",
                            "passed": False,
                            "decode_tokens_per_second": 90.0,
                        },
                    ],
                },
            )
            [item] = evidence.collect(root)
            self.assertEqual(item.engine, "Strata")
            self.assertIs(item.rung, Rung.CODING)
            self.assertFalse(item.passed)
            self.assertEqual(item.detail, "1/2 tasks, decode median 95.0 tok/s")

    def test_an_explicit_evidence_block_wins_over_legacy_results(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            base = "inference_engines/benchmark_coding_engines/unreviewed/2026-12-03/1796339549762644700/artifacts"
            self._write(
                root,
                f"{base}/report.json",
                {
                    "name": "inference_engines/benchmark_coding_engines",
                    "evidence": {
                        "kind": "context",
                        "passed": True,
                        "engine": "llamacpp",
                        "model": "Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf",
                        "context_window": 131072,
                        "detail": "128K repo run",
                    },
                },
            )
            self._write(
                root,
                f"{base}/results.json",
                [{"engine": "llamacpp", "model": "ignored", "decode_tokens_per_second": 1.0}],
            )
            [item] = evidence.collect(root)
            self.assertIs(item.rung, Rung.CONTEXT)
            self.assertEqual(item.engine, "llama.cpp")
            self.assertEqual(item.model, "Qwen4-35B-A3B-UD-IQ3_XXS.gguf")
            self.assertEqual(item.detail, "128K repo run")

    def test_the_block_schema_carries_the_rung(self):
        block = evidence._evidence_block(
            kind="bug-hunt", passed=True, engine="llamacpp", model="Muse", context_window=131072, detail="fixed"
        )
        self.assertEqual(block["rung"], "task")
        self.assertEqual(block["engine"], "llama.cpp")
        self.assertEqual(block["schema"], 1)


class RenderTests(unittest.TestCase):
    def _records(self):
        return [
            record(
                "llama.cpp", "qwen", Rung.SCREEN, day="2026-12-01", run_id=RUN_ONE, kind="screen", detail="decode 30"
            ),
            record("llama.cpp", "qwen", Rung.TASK, day="2026-12-03", run_id=RUN_THREE, detail="bug fixed"),
        ]

    def test_the_page_names_current_superseded_and_failed_records(self):
        records = [
            *self._records(),
            record("Strata", "qwen", Rung.TASK, passed=False, day="2026-12-04", run_id="1000000000000000004"),
        ]
        text = page._render(records)
        self.assertIn("Generated by `python -m src.tools.reporting.evidence_ladder`; do not edit by hand.", text)
        self.assertIn("| llama.cpp / qwen | task | 2026-12-03 | 1000000000000000003 | bug fixed |", text)
        self.assertIn(f"| llama.cpp / qwen | screen-32k | 2026-12-01 | {RUN_ONE} | {RUN_THREE} |", text)
        self.assertIn("| Strata / qwen | task | 2026-12-04 | 1000000000000000004 |  |", text)
        self.assertIn("| llama.cpp | task 2026-12-03 (supersedes screen-32k) |", text)

    def test_the_snapshot_carries_one_entry_per_engine(self):
        payload = json.loads(page._snapshot_text(self._records()))
        self.assertEqual(payload["_generated_by"], "python -m src.tools.reporting.evidence_ladder")
        self.assertEqual(
            payload["engines"]["llama.cpp"],
            {"date": "2026-12-03", "run_id": RUN_THREE, "rung": "task", "supersedes": ["screen-32k"]},
        )

    def test_a_ladder_cell_reads_its_entry(self):
        self.assertEqual(
            page.ladder_cell({"rung": "task", "date": "2026-12-03", "supersedes": ["screen-32k"]}),
            "task 2026-12-03 (supersedes screen-32k)",
        )


if __name__ == "__main__":
    unittest.main()
