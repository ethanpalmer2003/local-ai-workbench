"""The engine roster is a render of one data file, so it cannot drift from the facts it shows."""

import json
import tempfile
import unittest
from pathlib import Path

from src.config.shared import inference_engines as engines
from src.tools.reporting import engine_roster as roster


class EngineRosterTests(unittest.TestCase):
    def test_every_engine_appears_once_and_support_order_is_broad_to_specific(self):
        records = engines.engines()
        ordered = roster._rows(records)
        self.assertEqual(len(ordered), len(records))
        self.assertEqual({entry.engine for entry in ordered}, {entry.engine for entry in records})
        keys = [
            (engines.SPECIFICITIES.index(entry.specificity), engines.FOCUSES.index(entry.focus)) for entry in ordered
        ]
        self.assertEqual(keys, sorted(keys))
        for position, entry in enumerate(ordered[1:], 1):
            previous = ordered[position - 1]
            if (previous.specificity, previous.focus) == (entry.specificity, entry.focus):
                self.assertLessEqual(roster.ORDER.index(previous.status), roster.ORDER.index(entry.status))

    def test_a_behind_engine_renders_the_cause_and_revisit_it_declares(self):
        avalon = engines._named("Avalon")
        self.assertIsNotNone(avalon)
        assert avalon is not None
        self.assertTrue(avalon.cause and avalon.revisit)
        text = roster._render([avalon], {})
        self.assertIn("| Avalon | amd | architecture |", text)
        self.assertIn(avalon.cause, text)
        self.assertIn(avalon.revisit, text)

    def test_hipfire_is_linux_only_untested(self):
        hipfire = engines._named("hipfire")
        self.assertIsNotNone(hipfire)
        assert hipfire is not None
        self.assertIs(hipfire.status, engines.EngineStatus.UNTESTED)
        self.assertEqual(hipfire.os, ("linux",))
        self.assertIn("Linux only.", hipfire.evidence)
        text = roster._render([hipfire], {})
        self.assertIn("| hipfire | amd | vendor |", text)
        self.assertIn("| optimized | untested |", text)

    def test_the_page_names_its_owner_and_the_command_that_writes_it(self):
        text = roster._render(engines.engines())
        self.assertIn("src.tools.reporting.engine_roster", text)
        self.assertIn("inference_engines.yaml", text)
        self.assertIn("GENERATED-EVIDENCE-LADDER.md", text)

    def test_sparse_variants_render_and_resolve_most_specific_scope(self):
        avalon = engines._named("Avalon")
        self.assertIsNotNone(avalon)
        assert avalon is not None
        self.assertIs(engines._status_for(avalon, os="linux"), engines.EngineStatus.UNTESTED)
        self.assertIn("linux+hrx: untested", roster._render([avalon], {}))

    def test_hrx_windows_routes_are_parked(self):
        hrx = engines._named("HRX")
        self.assertIsNotNone(hrx)
        assert hrx is not None
        self.assertIs(hrx.status, engines.EngineStatus.UNTESTED)
        self.assertEqual(hrx.os, ("linux",))
        self.assertEqual(hrx.variants, ())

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

    def test_non_gguf_engines_record_model_format_and_sources(self):
        caldera = engines._named("Caldera")
        loom = engines._named("Loom")
        hipfire = engines._named("hipfire")
        self.assertIsNotNone(caldera)
        self.assertIsNotNone(loom)
        self.assertIsNotNone(hipfire)
        assert caldera is not None and loom is not None and hipfire is not None
        self.assertIn("Basalt", caldera.model_format or "")
        self.assertIn("https://huggingface.co/collections/yassinsolim/caldera-models", caldera.model_sources)
        self.assertIn("Loom", loom.model_format or "")
        self.assertIn("https://huggingface.co/loom-fun/models?sort=downloads#repos", loom.model_sources)
        self.assertIn("hipfire", hipfire.model_format or "")
        self.assertIn("https://huggingface.co/hipfire-models", hipfire.model_sources)
        text = roster._render([caldera], {})
        self.assertIn("| Model format | Model sources |", text)
        self.assertIn(caldera.model_format or "", text)
        self.assertIn("caldera-models", text)

    def test_model_sources_must_be_http_urls(self):
        with self.assertRaisesRegex(ValueError, "model_sources"):
            engines._entry(
                {
                    "engine": "bad-sources",
                    "status": "untested",
                    "evidence": "fixture",
                    "builds": ["rocm"],
                    "focus": "generic",
                    "specificity": "generic",
                    "targets": [],
                    "moe_optimized": False,
                    "model_sources": ["not-a-url"],
                },
                1,
            )

    def test_engine_links_must_be_http_urls(self):
        with self.assertRaisesRegex(ValueError, "http"):
            engines._entry(
                {
                    "engine": "bad-links",
                    "status": "untested",
                    "evidence": "fixture",
                    "builds": ["rocm"],
                    "focus": "generic",
                    "specificity": "generic",
                    "targets": [],
                    "moe_optimized": False,
                    "links": ["not-a-url"],
                },
                1,
            )

    def test_support_classification_and_new_amd_engines(self):
        caldera = engines._named("Caldera")
        krater = engines._named("Krater")
        radiance = engines._named("radiance")
        hipfire = engines._named("hipfire")
        vllm_radiance = engines._named("vllm-radiance")
        self.assertIsNotNone(caldera)
        self.assertIsNotNone(krater)
        self.assertIsNotNone(radiance)
        self.assertIsNotNone(hipfire)
        self.assertIsNotNone(vllm_radiance)
        assert caldera is not None and krater is not None and radiance is not None
        assert hipfire is not None and vllm_radiance is not None
        self.assertIs(caldera.status, engines.EngineStatus.WORKING)
        self.assertEqual(caldera.focus, "amd")
        self.assertEqual(caldera.specificity, "vendor")
        self.assertTrue(caldera.moe_optimized)
        self.assertEqual(caldera.os, ("windows", "linux"))
        self.assertIn("rx 7800 xt", caldera.targets)
        self.assertEqual(krater.os, ("windows",))
        self.assertEqual(krater.specificity, "card")
        self.assertIn("rx 7900 xtx", krater.targets)
        self.assertTrue(krater.moe_optimized)
        self.assertIn("rdna3", radiance.targets)
        self.assertIn("gfx110x", radiance.targets)
        self.assertTrue(radiance.moe_optimized)
        self.assertEqual(hipfire.specificity, "vendor")
        self.assertIn("gfx110x", hipfire.targets)
        self.assertTrue(hipfire.moe_optimized)
        self.assertEqual(vllm_radiance.specificity, "card")
        self.assertIn("rx 9700", vllm_radiance.targets)
        text = roster._render([caldera, krater], {})
        self.assertIn("| Caldera | amd | vendor |", text)
        self.assertIn("| Krater | amd | card |", text)

    def test_support_classification_rejects_inconsistent_records(self):
        base = {
            "engine": "fixture",
            "status": "untested",
            "evidence": "fixture",
            "builds": ["rocm"],
            "focus": "amd",
            "specificity": "vendor",
            "targets": [],
            "moe_optimized": False,
            "gpu": ["amd"],
        }
        invalid = (
            {"focus": "generic", "specificity": "vendor"},
            {"specificity": "architecture"},
            {"focus": "generic", "specificity": "generic", "targets": ["rdna3"]},
            {"focus": "nvidia"},
            {"moe_optimized": "yes"},
            {"targets": ["rdna3", "rdna3"]},
            {"targets": None},
            {"focus": None},
        )
        for change in invalid:
            with self.subTest(change=change), self.assertRaises(ValueError):
                engines._entry(dict(base, **change), 1)

    def test_the_committed_page_is_the_render_of_the_current_file(self):
        self.assertEqual(roster.OUTPUT.read_text(encoding="utf-8"), roster._render(engines.engines(family="llm")))


if __name__ == "__main__":
    unittest.main()
