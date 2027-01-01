"""Model restore destinations and explicit selection. No network access."""

import contextlib
import hashlib
import io
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from scripts.download.models import cli_download, hub_transfer, transfer
from scripts.download.models import download_catalog as download
from scripts.download.models.http_transfer import download_verified
from scripts.download.models.hub_sources import RevisionTooYoungError, aged_revision, parse_url, require_downloadable
from scripts.tests.shared.http_fixtures import http_response
from scripts.tests.shared.paths import CasePaths


class ModelCatalogTests(unittest.TestCase):
    def test_chat_candidates_use_capabilities_across_storage_owners(self):
        from scripts.config.models import api as models
        from scripts.launchers.llamacpp import chat_models

        expected = {row.label for row in models.MODELS if row.category in models.CHAT_CATEGORIES}
        self.assertEqual({row["id"] for row in chat_models.catalog()}, expected)
        self.assertTrue(any(key.startswith("llm/chat_models/") for key in expected))
        self.assertFalse(any("mmproj" in key.lower() for key in expected))
        with self.assertRaises(ValueError):
            chat_models.path("llm/multilingual_models/mmproj-BF16.gguf")

    def test_audit_and_metadata_keep_registry_coverage(self):
        from scripts.config.models import api as models
        from scripts.download.models import analyze_model, model_sync

        self.assertTrue(all(row.path.is_relative_to(model_sync.MODEL_ROOTS[row.group]) for row in models.MODELS))
        self.assertNotIn("strata", model_sync.MODEL_ROOTS, "retired Strata model data is not scanned")
        rows = analyze_model._discover(installed=lambda _roots: set())
        gemma = next(row for row in models.MODELS if row.label == "llm/multilingual_models/gemma-4-E4B-it-IQ4_XS.gguf")
        metadata = rows[str(gemma.path.resolve())]["registry"][0]
        self.assertNotIn("roles", metadata)

    def test_tracked_catalog_keeps_civitai_downloads_and_loras_in_the_overlay(self):
        """Civitai-served downloads and LoRA weights are personal: overlay entries, never tracked rows."""
        from scripts.config.models.catalog import load_catalog

        for model in load_catalog(overlay=False):
            self.assertNotIn("civitai.com", model.url or "", model.label)
            self.assertNotIn("/lora/", model.destination, model.label)

    def test_https_assets_verify_before_publication_and_preserve_bad_download(self):
        response = http_response(b"asset")

        def getter(*_args: object, **_kwargs: object) -> Any:
            return response

        with CasePaths(__file__).temporary_directory() as folder:
            destination = Path(folder) / "model.bin"
            download_verified(response.url, destination, hashlib.sha256(b"asset").hexdigest(), getter=getter)
            self.assertEqual(destination.read_bytes(), b"asset")
            with self.assertRaisesRegex(ValueError, "mismatch"):
                download_verified(response.url, Path(folder) / "bad.bin", "0" * 64, getter=getter)
            self.assertFalse((Path(folder) / "bad.bin").exists())
            self.assertEqual(len(list(Path(folder).glob("bad.bin.*.part"))), 1)

    def test_civitai_downloads_carry_the_env_token(self):
        import os

        seen: dict[str, object] = {}

        def getter(*_args: object, **kwargs: object) -> Any:
            seen.update(kwargs)
            return http_response(b"asset")

        original = os.environ.get("CIVITAI_TOKEN")
        os.environ["CIVITAI_TOKEN"] = "x" * 10
        try:
            with CasePaths(__file__).temporary_directory() as folder:
                download_verified(
                    "https://civitai.com/api/download/models/1",
                    Path(folder) / "model.bin",
                    hashlib.sha256(b"asset").hexdigest(),
                    getter=getter,
                )
        finally:
            if original is None:
                os.environ.pop("CIVITAI_TOKEN", None)
            else:
                os.environ["CIVITAI_TOKEN"] = original
        self.assertEqual(seen.get("headers"), {"Authorization": "Bearer " + "x" * 10})

    def test_https_assets_require_checksum_before_network_access(self):
        calls: list[tuple[object, ...]] = []

        def getter(*args: object, **_kwargs: object) -> Any:
            calls.append(args)
            return None

        with self.assertRaisesRegex(ValueError, "pinned SHA256"):
            download_verified("https://example.test/model", Path("unused"), None, getter=getter)
        self.assertEqual(calls, [])

    def test_range_resume_uses_shared_token_and_verifies_before_publishing(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            partial, destination = root / "partial", root / "model.gguf"
            partial.write_bytes(b"GG")
            payload = b"GGUF-data"
            metadata = SimpleNamespace(size=len(payload), etag=hashlib.sha256(payload).hexdigest())
            response = http_response(payload[2:], status=206, headers={"Content-Range": "bytes 2-8/9"})
            calls: list[dict[str, Any]] = []

            class Session:
                def get(self, url: str, *, headers: dict[str, str], timeout: object) -> Any:
                    calls.append({"url": url, "headers": headers, "timeout": timeout})
                    return response

            info_tokens: list[str | None] = []
            header_tokens: list[str | None] = []

            def metadata_for(_url: str, token: str | None = None) -> SimpleNamespace:
                info_tokens.append(token)
                return metadata

            def headers_for(token: str | None = None) -> dict[str, str]:
                header_tokens.append(token)
                return {"Authorization": "Bearer test"}

            seams = hub_transfer.RangeSeams(
                token="test-token", metadata_for=metadata_for, headers_for=headers_for, session_get=lambda: Session()
            )
            hub_transfer.download_ranges(
                parse_url("https://huggingface.co/owner/repo/resolve/revision/model.gguf"),
                destination,
                partial,
                seams=seams,
            )
            self.assertEqual(info_tokens, ["test-token"])
            self.assertEqual(header_tokens, ["test-token"])
            self.assertEqual(calls[0]["headers"]["Range"], "bytes=2-8")
            self.assertEqual(destination.read_bytes(), payload)
            self.assertFalse(partial.exists())

    def test_nested_source_is_materialized_at_exact_consumer_path(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            cached = root / "cached.gguf"
            cached.write_bytes(b"model")
            model = download.ModelDownload(
                "audiocpp",
                "voice",
                "https://huggingface.co/owner/repo/blob/v1/nested/source.gguf",
                "models/audio/consumer.gguf",
            )
            calls: list[dict[str, Any]] = []

            def fetch(**kwargs: Any) -> str:
                calls.append(kwargs)
                return str(cached)

            target = model.path_in(root)
            aged = [SimpleNamespace(commit_id="a" * 40, created_at=datetime.now(UTC) - timedelta(days=30))]
            download.download_model(model, data_dir=root, downloader=fetch, commits_for=lambda _r, _v: aged)
            self.assertEqual(target.read_bytes(), b"model")
            self.assertEqual(calls[0]["filename"], "nested/source.gguf")
            self.assertEqual(calls[0]["revision"], "a" * 40)
            self.assertEqual(calls[0]["local_dir"], str(transfer._staging_dir(model, target)))

    def test_a_branch_revision_resolves_to_its_aged_commit(self):
        now = datetime.now(UTC)
        commits = [
            SimpleNamespace(commit_id="f" * 40, created_at=now - timedelta(days=1)),
            SimpleNamespace(commit_id="a" * 40, created_at=now - timedelta(days=30)),
        ]
        source = parse_url("https://huggingface.co/o/r/blob/main/model.gguf")
        self.assertEqual(aged_revision(source, commits_for=lambda _r, _v: commits), "a" * 40)

    def test_a_young_pin_defers_and_an_aged_pin_stays(self):
        now = datetime.now(UTC)
        source = parse_url(f"https://huggingface.co/o/r/blob/{'b' * 40}/model.gguf")
        young = [SimpleNamespace(commit_id="b" * 40, created_at=now - timedelta(days=1))]
        with self.assertRaises(RevisionTooYoungError):
            aged_revision(source, commits_for=lambda _r, _v: young)
        aged = [SimpleNamespace(commit_id="b" * 40, created_at=now - timedelta(days=30))]
        self.assertEqual(aged_revision(source, commits_for=lambda _r, _v: aged), "b" * 40)

    def test_a_branch_with_no_aged_commit_defers(self):
        now = datetime.now(UTC)
        commits = [SimpleNamespace(commit_id="f" * 40, created_at=now - timedelta(days=1))]
        source = parse_url("https://huggingface.co/o/r/blob/main/model.gguf")
        with self.assertRaises(RevisionTooYoungError):
            aged_revision(source, commits_for=lambda _r, _v: commits)

    def test_existing_consumer_file_skips_hub_and_range_downloads(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            model = download.ModelDownload(
                "audiocpp",
                "drama",
                "https://huggingface.co/Jmica/Drama-3-GGUF/blob/main/model.gguf",
                "speech/both/audiocpp/model.gguf",
            )
            fetch_calls: list[dict[str, Any]] = []
            range_calls: list[tuple[object, ...]] = []

            def fetch(**kwargs: Any) -> str:
                fetch_calls.append(kwargs)
                return "unused"

            def loader(*args: object) -> None:
                range_calls.append(args)

            target = model.path_in(root)
            target.parent.mkdir(parents=True)
            target.write_bytes(b"existing-model")
            download.download_model(model, data_dir=root, downloader=fetch, range_loader=loader)
            download.download_model(model, range_download=True, data_dir=root, downloader=fetch, range_loader=loader)
            self.assertEqual(fetch_calls, [])
            self.assertEqual(range_calls, [])
            self.assertEqual(target.read_bytes(), b"existing-model")

    def test_verify_reports_an_installed_file_that_no_longer_matches_its_digest(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "good.gguf").write_bytes(b"weights")
            (root / "bad.gguf").write_bytes(b"weights")
            entries = [
                download.ModelDownload("a", "a/good", None, "good.gguf", sha256=hashlib.sha256(b"weights").hexdigest()),
                download.ModelDownload("a", "a/bad", None, "bad.gguf", sha256="0" * 64),
            ]
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(download._verify(entries, data_dir=root), 1)
        self.assertIn("a/bad", output.getvalue())
        self.assertIn("[FAIL] 1 digest mismatch(es)", output.getvalue())

    def test_verify_passes_a_matching_digest_and_skips_what_it_cannot_judge(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "good.gguf").write_bytes(b"weights")
            entries = [
                download.ModelDownload("a", "a/good", None, "good.gguf", sha256=hashlib.sha256(b"weights").hexdigest()),
                download.ModelDownload("a", "a/missing", None, "absent.gguf", sha256=None),
                download.ModelDownload("a", "a/undigested", None, "good.gguf", sha256=None),
            ]
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(download._verify(entries, data_dir=root), 0)
        self.assertIn("[OK] every installed file with a recorded digest matches it", output.getvalue())
        self.assertIn("a/missing", output.getvalue())
        self.assertIn("no digest", output.getvalue())

    def test_verify_and_download_cannot_be_combined(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            download.main(["--verify", "--download"])

    def test_listing_does_not_download_and_group_selects_catalog_entries(self):
        calls: list[tuple[Any, ...]] = []

        def fetch(*args: object) -> None:
            calls.append(args)

        with contextlib.redirect_stdout(io.StringIO()):
            download.main(["--list"], download_fn=fetch)
            self.assertEqual(calls, [])
            download.main(["--group", "llamacpp", "--download", "--yes"], download_fn=fetch)
            self.assertTrue(calls)
            self.assertTrue(all(call[0].group == "llamacpp" for call in calls))

    def test_download_without_a_filter_covers_sourced_catalog_entries(self):
        calls: list[tuple[object, ...]] = []

        def fetch(*args: object) -> None:
            calls.append(args)

        with contextlib.redirect_stdout(io.StringIO()):
            download.main(["--download", "--yes"], download_fn=fetch)
        self.assertEqual(len(calls), sum(1 for model in download.MODELS if model.url))

    def test_catalog_labels_and_destinations_are_unique_and_relative(self):
        self.assertEqual(len(download.MODELS), len({model.label for model in download.MODELS}))
        self.assertEqual(len(download.MODELS), len({model.destination for model in download.MODELS}))
        sources = [
            parse_url(model.url)
            for model in download.MODELS
            if model.url is not None and model.url.startswith("https://huggingface.co/")
        ]
        self.assertEqual(len(sources), len(set(sources)))
        for model in download.MODELS:
            if model.url and not model.url.startswith("https://huggingface.co/"):
                self.assertTrue(model.url.startswith("https://"))
                self.assertRegex(model.sha256 or "", r"^[a-f0-9]{64}$")
            self.assertFalse(Path(model.destination).is_absolute())
            self.assertNotIn("..", Path(model.destination).parts)

    def test_ids_render_from_the_tracked_catalog_only(self):
        """a caller that passes models must not smuggle an overlay label into the tracked file."""
        from scripts.config.models import catalog

        with CasePaths(__file__).temporary_directory() as folder:
            overlay = Path(folder) / "models.overlay.yaml"
            overlay.write_text(
                "models:\n"
                "  - category: llm-coding\n"
                "    label: llm/overlay-fixture.gguf\n"
                "    filename: overlay-fixture.gguf\n",
                encoding="utf-8",
            )
            catalog.clear_cache()
            try:
                self.assertIn(
                    "llm/overlay-fixture.gguf", {model.label for model in catalog.load_catalog(overlay_path=overlay)}
                )
                self.assertNotIn("overlay-fixture", catalog.render_ids())
                self.assertNotIn("overlay-fixture", catalog.render_ids(catalog.load_catalog(overlay=False)))
                with self.assertRaisesRegex(ValueError, "overlay"):
                    catalog.write_ids(catalog.load_catalog(overlay_path=overlay))
            finally:
                catalog.clear_cache()

    def test_qwen4_downloads_allow_main_and_shared_ple_but_block_bundled_tables(self):
        base = "https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/blob/main/"
        require_downloadable(parse_url(base + "UD-Q5_K_S/Qwen4-35B-A3B-UD-Q5_K_S-00001-of-00002.gguf"))
        require_downloadable(parse_url(base + "UD-Q8_K_XL/Qwen4-35B-A3B-UD-Q8_K_XL-00002-of-00002.gguf"))
        for path in (
            "UD-Q5_K_S/Qwen4-35B-A3B-UD-Q5_K_S-00002-of-00002.gguf",
            "UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf",
            "engram/Qwen4-35B-A3B-engram-Q5_1.gguf_file",
        ):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "Q8_K_XL-PLE"):
                require_downloadable(parse_url(base + path))
        for model in download.MODELS:
            if model.url and model.url.startswith("https://huggingface.co/"):
                require_downloadable(parse_url(model.url))

    def test_qwen4_bundled_table_is_refused_before_fetch_or_cli_download(self):
        url = (
            "https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/blob/main/"
            "UD-Q5_K_S/Qwen4-35B-A3B-UD-Q5_K_S-00002-of-00002.gguf"
        )
        model = download.ModelDownload("llamacpp", "llm/coding_models/Qwen4-35B-A3B-UD-Q5_K_S", url, "model.gguf")
        calls: list[tuple[object, ...]] = []
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            with self.assertRaisesRegex(ValueError, "Q8_K_XL-PLE"):
                download.download_model(model, data_dir=root, downloader=lambda **kwargs: calls.append(kwargs))
            with self.assertRaisesRegex(ValueError, "Q8_K_XL-PLE"):
                download.download_model(
                    model, range_download=True, data_dir=root, range_loader=lambda *args: calls.append(args)
                )
            with self.assertRaisesRegex(ValueError, "Q8_K_XL-PLE"):
                cli_download._download_file(
                    "unsloth/Qwen4-35B-A3B-GGUF",
                    "UD-Q5_K_S/Qwen4-35B-A3B-UD-Q5_K_S-00002-of-00002.gguf",
                    local_dir=root,
                    hub_download=lambda **kwargs: calls.append(kwargs),
                )
            with self.assertRaisesRegex(ValueError, "snapshot download is blocked"):
                cli_download._download_snapshot(
                    "unsloth/Qwen4-35B-A3B-GGUF",
                    local_dir=root,
                    snapshot_download=lambda **kwargs: calls.append(kwargs),
                )
        self.assertEqual(calls, [])

    def test_a_label_that_disagrees_with_its_destination_is_refused(self):
        from scripts.config.models import catalog

        entry = {"category": "llm-coding", "label": "llm/alpha.gguf", "filename": "beta.gguf"}
        with self.assertRaisesRegex(ValueError, "label must equal"):
            catalog.validate_entries([entry])

    def test_a_destination_outside_its_stage_family_folder_is_refused(self):
        from scripts.config.models import catalog

        entry = {"category": "image", "label": "llm/model.gguf", "filename": "model.gguf"}
        with self.assertRaisesRegex(ValueError, "stage family folder"):
            catalog.validate_entries([entry])

    def test_package_metadata_names_only_existing_models_and_prunes_retired_members(self):
        from scripts.config import project_config
        from scripts.config.models import packages

        packages.validate_packages()
        source = (project_config.CONFIG_DIR / "models/packages.py").read_text(encoding="utf-8")
        primary = "asr/qwen3-asr-0.6b-q8_0/Qwen3-ASR-0.6B-Q8_0.gguf"
        sidecar = "asr/silero-vad/silero-vad-309K-v6.2-F32.gguf"
        kept, problems = packages.prune_package_source(source, sidecar)
        self.assertEqual(problems, [])
        self.assertEqual(kept.count(sidecar), 1)
        self.assertIn(primary, kept)
        dropped, problems = packages.prune_package_source(source, primary)
        self.assertEqual(problems, [])
        self.assertNotIn("asr/qwen3-asr-0.6b-q8_0", dropped)
        self.assertIn("asr/qwen3-asr-1.7b-q8_0", dropped)

    def test_a_filename_that_disagrees_with_its_destination_is_refused(self):
        from scripts.config.models import catalog

        entry = {
            "category": "llm-coding",
            "label": "llamacpp/mismatched-fixture",
            "filename": "one.gguf",
            "destination": "llm/two.gguf",
        }
        with self.assertRaisesRegex(ValueError, "does not match its destination"):
            catalog.validate_entries([entry])


if __name__ == "__main__":
    unittest.main()
