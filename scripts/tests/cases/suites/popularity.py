"""Popularity inventory: typed fakes per registry, cache written beside model metadata."""

import contextlib
import io
import unittest
from pathlib import Path
from types import SimpleNamespace

from scripts.config.models.catalog import MODELS
from scripts.download import popularity
from scripts.download.frameworks import framework_catalog as cfg
from scripts.download.models.hub_sources import parse_url
from scripts.tests.shared.paths import CasePaths


class PopularityTests(unittest.TestCase):
    def _fakes(self):
        repos = sorted({tool.repo for tool in cfg.TOOLS if tool.repo})

        def github_get(url: str) -> dict:
            repo = url.rsplit("/repos/", 1)[-1]
            if repo == repos[2]:
                raise RuntimeError("boom")
            stars = {repos[0]: 500, repos[1]: 5}.get(repo, 50)
            return {"stargazers_count": stars, "forks_count": stars // 10}

        model_repos = sorted(
            {parse_url(m.url).repo_id for m in MODELS if m.url and m.url.startswith("https://huggingface.co/")}
        )

        def hf_info(repo: str) -> SimpleNamespace:
            return SimpleNamespace(downloads=1000, likes=10, private=repo == model_repos[0], gated=False)

        class Response:
            def __init__(self, payload: dict) -> None:
                self.payload = payload

            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict:
                return self.payload

        def http_get(url: str, **_kwargs: object) -> Response:
            if "npmjs" in url:
                return Response({"downloads": 42})
            return Response({"data": {"last_month": 7}})

        return repos, github_get, hf_info, http_get

    def test_refresh_caches_every_class_and_prints_private_separately(self):
        repos, github_get, hf_info, http_get = self._fakes()
        with CasePaths(__file__).temporary_directory() as folder:
            cache = Path(folder) / "popularity.json"
            payload = popularity.refresh(
                github_get=github_get,
                hf_info=hf_info,
                http_get=http_get,
                direct_dependencies=["requests"],
                cache_path=cache,
            )
            self.assertTrue(cache.is_file())
            by_repo = {row["repo"]: row for row in payload["frameworks"]}
            self.assertEqual(by_repo[repos[0]]["stars"], 500)
            self.assertEqual(by_repo[repos[2]].get("error"), "boom")
            packages = {(row["source"], row["name"]): row.get("monthly_downloads") for row in payload["packages"]}
            self.assertEqual(packages[("pypi", "requests")], 7)
            self.assertTrue(any(name == "typescript" for _source, name in packages))
            unrankable = {entry["name"] for entry in payload["unrankable"]}
            self.assertIn("coding_agent/deepseek", unrankable)
            with contextlib.redirect_stdout(io.StringIO()) as output:
                popularity.print_rankings(payload)
        text = output.getvalue()
        self.assertIn("framework repo", text)
        self.assertIn("Private or gated model repos", text)
        self.assertIn("[UNRANKABLE]", text)
        self.assertIn("[WARN] framework", text)

    def test_bands_split_quartiles_and_leave_small_sets_unbanded(self):
        self.assertEqual(
            popularity._bands(8), ["mainstream", "mainstream", "mid", "mid", "mid", "mid", "niche", "niche"]
        )
        self.assertEqual(popularity._bands(3), ["mid", "mid", "mid"])
        self.assertEqual(popularity._bands(0), [])
