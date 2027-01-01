"""The engine roster is a render of one data file, so it cannot drift from the facts it shows."""

import json
import tempfile
import unittest
from pathlib import Path

from scripts.config.shared import inference_engines as engines
from scripts.tools.reporting import engine_roster as roster


class EngineRosterTests(unittest.TestCase):
    def test_every_engine_appears_once_and_statuses_follow_the_reading_order(self):
        records = engines.engines()
        ordered = roster._rows(records)
        self.assertEqual(len(ordered), len(records))
        self.assertEqual({entry.engine for entry in ordered}, {entry.engine for entry in records})
        ranks = [roster.ORDER.index(entry.status) for entry in ordered]
        self.assertEqual(ranks, sorted(ranks))

    def test_a_behind_engine_renders_the_cause_and_revisit_it_declares(self):
        avalon = engines._named("Avalon")
        self.assertIsNotNone(avalon)
        assert avalon is not None
        text = roster._render([avalon], {})
        self.assertIn("| Avalon | behind |", text)
        self.assertIn("it earns another look", text)

    def test_a_blocked_engine_keeps_its_date_and_cause(self):
        hipfire = engines._named("hipfire")
        self.assertIsNotNone(hipfire)
        assert hipfire is not None
        self.assertIs(hipfire.status, engines.EngineStatus.BLOCKED)
        self.assertTrue(hipfire.cause and hipfire.revisit)
        self.assertIn("| hipfire | blocked |  | 2026-12-09, v0.4.8 |", roster._render([hipfire], {}))

    def test_the_page_names_its_owner_and_the_command_that_writes_it(self):
        text = roster._render(engines.engines())
        self.assertIn("scripts.tools.reporting.engine_roster", text)
        self.assertIn("inference_engines.yaml", text)
        self.assertIn("GENERATED-EVIDENCE-LADDER.md", text)

    def test_sparse_variants_render_and_resolve_most_specific_scope(self):
        hrx = engines._named("HRX")
        self.assertIsNotNone(hrx)
        assert hrx is not None
        self.assertIs(engines._status_for(hrx, os="windows"), engines.EngineStatus.BROKEN)
        self.assertIs(engines._status_for(hrx, os="linux"), engines.EngineStatus.UNTESTED)
        self.assertIn("linux: untested", roster._render([hrx], {}))

    def test_the_ladder_column_renders_a_snapshot_cell(self):
        avalon = engines._named("Avalon")
        assert avalon is not None
        text = roster._render([avalon], {"Avalon": "context-128k 2026-12-01 (supersedes screen-32k)"})
        self.assertIn("| context-128k 2026-12-01 (supersedes screen-32k) |", text)

    def test_ladder_cells_read_the_tracked_snapshot_shape(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "engine-evidence.json"
            path.write_text(
                json.dumps({"engines": {"Loom": {"rung": "serve", "date": "2026-12-25", "supersedes": []}}}),
                encoding="utf-8",
            )
            self.assertEqual(roster._ladder_cells(path), {"Loom": "serve 2026-12-25"})

    def test_radiance_links_are_recorded_and_rendered(self):
        radiance = engines._named("radiance")
        vllm_radiance = engines._named("vllm-radiance")
        self.assertIsNotNone(radiance)
        self.assertIsNotNone(vllm_radiance)
        assert radiance is not None and vllm_radiance is not None
        radiance_url = "https://git.stilldeadco.de/radiance/radiance-ro/commits/branch/main"
        vllm_url = "https://github.com/magiccodingman/vllm-radiance"
        self.assertEqual(radiance.links, (radiance_url,))
        self.assertEqual(vllm_radiance.links, (vllm_url,))
        self.assertEqual(vllm_radiance.repo, "magiccodingman/vllm-radiance")
        text = roster._render([radiance, vllm_radiance], {})
        self.assertIn(f"]({radiance_url})", text)
        self.assertIn(f"]({vllm_url})", text)

    def test_exllama_record_keeps_amd_constraints_and_links(self):
        entry = engines._named("TabbyAPI (ExLlamaV3)")
        self.assertIsNotNone(entry)
        assert entry is not None
        urls = (
            "https://www.reddit.com/r/LocalLLaMA/comments/1yqurqz/exllamav3_now_supports_amd_and_has_for_a_while/",
            "https://github.com/turboderp-org/exllamav3",
            "https://github.com/theroyallab/tabbyAPI",
        )
        self.assertEqual(entry.links, urls)
        self.assertEqual(entry.repo, "theroyallab/tabbyAPI")
        self.assertIn("ROCm 10.0 + torch 2.13", entry.evidence)
        self.assertIn("ROCm 10.3/10.4", entry.evidence)
        text = roster._render([entry], {})
        for url in urls:
            self.assertIn(f"]({url})", text)

    def test_loom_setup_points_at_the_model_catalog(self):
        entry = engines._named("Loom")
        self.assertIsNotNone(entry)
        assert entry is not None
        url = "https://huggingface.co/loom-fun/models?sort=downloads#repos"
        self.assertEqual(entry.links, (url,))
        self.assertIn("loom-fun", entry.note or "")
        self.assertIn(f"]({url})", roster._render([entry], {}))

    def test_engine_links_must_be_http_urls(self):
        with self.assertRaisesRegex(ValueError, "http"):
            engines._entry(
                {
                    "engine": "bad-links",
                    "status": "untested",
                    "evidence": "fixture",
                    "builds": ["rocm"],
                    "links": ["not-a-url"],
                },
                1,
            )

    def test_the_committed_page_is_the_render_of_the_current_file(self):
        self.assertEqual(roster.OUTPUT.read_text(encoding="utf-8"), roster._render(engines.engines()))


if __name__ == "__main__":
    unittest.main()
