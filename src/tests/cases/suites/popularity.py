"""Popularity inventory: typed fakes per registry, cache written beside model metadata."""

import contextlib
import io
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from src.config.models.catalog import MODELS
from src.download import popularity
from src.download.frameworks import framework_catalog as cfg
from src.download.models.hub_sources import parse_url
from src.tests.shared.paths import CasePaths


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self.payload


def _fake_http(url: str, **_kwargs: object) -> _FakeResponse:
    """One canned payload per registry endpoint the popularity refresh reads."""
    if "downloads/point" in url:
        return _FakeResponse({"downloads": 42})
    if "registry.npmjs.org" in url:
        return _FakeResponse({"time": {"modified": "2024-06-01T00:00:00Z"}})
    if "pypistats" in url:
        return _FakeResponse({"data": {"last_month": 7}})
    return _FakeResponse({"info": {"version": "1.0"}, "releases": {"1.0": [{"upload_time": "2024-03-01T00:00:00Z"}]}})


class PopularityTests(unittest.TestCase):
    def _fakes(self):
        repos = sorted({tool.repo for tool in cfg.TOOLS if tool.repo})

        def github_get(url: str) -> dict[str, Any]:
            repo = url.rsplit("/repos/", 1)[-1]
            if repo == repos[2]:
                raise RuntimeError("boom")
            stars = {repos[0]: 500, repos[1]: 5}.get(repo, 50)
            pushed_year = {repos[0]: 2020, repos[1]: 2025}.get(repo, 2024)
            return {
                "stargazers_count": stars,
                "forks_count": stars // 10,
                "pushed_at": f"{pushed_year}-01-01T00:00:00Z",
            }

        model_repos = sorted(
            {parse_url(m.url).repo_id for m in MODELS if m.url and m.url.startswith("https://huggingface.co/")}
        )

        def hf_info(repo: str) -> SimpleNamespace:
            return SimpleNamespace(
                downloads=1000,
                downloads_all_time=5000,
                likes=10,
                private=repo == model_repos[0],
                gated=False,
                lastModified=datetime(2023, 1, 1, tzinfo=UTC),
            )

        def civitai_get(url: str, **kwargs: object) -> _FakeResponse:
            return _FakeResponse(
                {
                    "id": int(url.rsplit("/", 1)[-1]),
                    "modelId": 1,
                    "name": "fixture-version",
                    "stats": {"downloadCount": 9, "ratingCount": 3},
                    "updatedAt": "2024-02-01T00:00:00Z",
                }
            )

        return repos, github_get, hf_info, _fake_http, civitai_get

    def test_refresh_caches_every_class_and_prints_private_separately(self):
        repos, github_get, hf_info, http_get, civitai_get = self._fakes()
        with CasePaths(__file__).temporary_directory() as folder:
            cache = Path(folder) / "popularity.json"
            payload = popularity._refresh(
                github_get=github_get,
                hf_info=hf_info,
                http_get=http_get,
                civitai_get=civitai_get,
                direct_dependencies=["requests"],
                cache_path=cache,
            )
            self.assertTrue(cache.is_file())
            by_repo = {row["repo"]: row for row in payload["repos"]}
            self.assertEqual(by_repo[repos[0]]["stars"], 500)
            self.assertTrue(str(by_repo[repos[0]]["updated"]).startswith("2020"))
            self.assertEqual(by_repo[repos[2]].get("error"), "boom")
            self.assertIn("llama.cpp", by_repo["ggml-org/llama.cpp"]["engines"])
            self.assertIn("tools", by_repo["ggml-org/llama.cpp"])
            self.assertEqual(by_repo["ROCm/hrx-system"]["engines"], ["HRX", "Loom"])
            self.assertIn("radiance", {entry["name"] for entry in payload["unrankable"]})
            self.assertEqual(by_repo["magiccodingman/vllm-radiance"]["engines"], ["vllm-radiance"])
            self.assertIn("AudioCpp", by_repo["0xShug0/audio.cpp"]["engines"])
            self.assertIn("speech/both/audiocpp/vulkan", by_repo["0xShug0/audio.cpp"]["tools"])
            packages = {(row["source"], row["name"]): row.get("monthly_downloads") for row in payload["packages"]}
            self.assertEqual(packages[("pypi", "requests")], 7)
            self.assertTrue(any(name == "typescript" for _source, name in packages))
            expected_civitai = {m.label for m in MODELS if m.source_page and "civitai.com/models/" in m.source_page}
            covered = {label for row in payload["civitai"] for label in row["labels"]}
            self.assertEqual(covered, expected_civitai)
            model_rows = {row["repo"]: row for row in payload["models"]}
            ranked = next(iter(model_rows.values()))
            self.assertEqual(ranked["downloads"], 5000)
            self.assertEqual(ranked["downloads_recent"], 1000)
            with contextlib.redirect_stdout(io.StringIO()) as output:
                popularity._print_rankings(payload)
        text = output.getvalue()
        self.assertIn("updated", text)
        self.assertIn("framework repo", text)
        self.assertIn("engine repo", text)
        self.assertIn("Private or gated model repos", text)
        self.assertIn("[UNRANKABLE]", text)
        self.assertIn("[WARN] framework", text)
        with contextlib.redirect_stdout(io.StringIO()) as oldest:
            popularity._print_rankings(payload, oldest_first=True)
        self.assertLess(oldest.getvalue().index(repos[0]), oldest.getvalue().index(repos[1]))

    def test_civitai_rows_record_access_and_thumbs(self):
        def get(url: str, **_kwargs: object) -> _FakeResponse:
            if url.endswith("/models/715287"):
                return _FakeResponse(
                    {
                        "id": 715287,
                        "name": "fixture-model",
                        "availability": "Public",
                        "stats": {"downloadCount": 1234, "thumbsUpCount": 5},
                        "modelVersions": [{"updatedAt": "2024-05-01T00:00:00Z"}],
                    }
                )
            if "/models/" in url:
                return _FakeResponse({"availability": "Public"})
            return _FakeResponse(
                {
                    "id": 2705473,
                    "modelId": 194138,
                    "name": "fixture-version",
                    "stats": {"downloadCount": 669, "thumbsUpCount": 27},
                    "updatedAt": "2024-02-01T00:00:00Z",
                }
            )

        by_url = SimpleNamespace(
            url="https://civitai.com/api/download/models/2705473?type=Model", label="fixture", source_page=None
        )
        by_page = SimpleNamespace(url=None, label="fixture-model", source_page="https://civitai.com/models/715287/x")
        rows = popularity._civitai_rows(get, models=cast(Any, [by_url, by_page]))
        self.assertEqual(rows[0]["downloads"], 669)
        self.assertEqual(rows[0]["ratings"], 27)
        self.assertEqual(rows[0]["access"], "Public")
        self.assertEqual(rows[0]["labels"], ["fixture"])
        self.assertEqual(rows[1]["downloads"], 1234)
        self.assertEqual(rows[1]["labels"], ["fixture-model"])
        self.assertEqual(rows[1]["updated"], "2024-05-01T00:00:00Z")

    def test_bands_split_quartiles_and_leave_small_sets_unbanded(self):
        self.assertEqual(
            popularity._bands(8), ["mainstream", "mainstream", "mid", "mid", "mid", "mid", "niche", "niche"]
        )
        self.assertEqual(popularity._bands(3), ["mid", "mid", "mid"])
        self.assertEqual(popularity._bands(0), [])
