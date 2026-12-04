"""Shared download, startup, and memory contracts; no downloads or model launches."""

import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from scripts.download.input import split_from_csv, voice_model, voice_workflow
from scripts.download.models import cli_download
from scripts.launchers import launch_util, proxy_util
from scripts.launchers.llamacpp import llamacpp, llamacpp_proxy
from scripts.launchers.runtime import gpu_memory, gpu_selection
from scripts.review.checks.inventory_code import inspect_source
from scripts.shared.timing import timed
from scripts.tests.cases.koboldcpp.kobold_vram_estimate import kv_cache_mib
from scripts.tests.shared.paths import CasePaths
from scripts.tests.shared.process_fixtures import running_process


class SharedContracts(unittest.TestCase):
    def test_structure_audit_counts_elif_and_nested_functions_correctly(self):
        source = '''def example(value):
    """Not code.
    Still not code.
    """
    # Not code either.
    if value:
        return 1
    elif not value:
        return 2
    def nested():
        for item in value:
            if item:
                return item
    return nested()
'''
        outer, inner = inspect_source(source, "example.py")
        self.assertEqual((outer.code_lines, outer.depth), (7, 1))
        self.assertEqual((inner.code_lines, inner.depth), (4, 2))

    def test_structure_audit_measures_nested_control_flow(self):
        source = "def deep():\n    for a in []:\n        if a:\n            while a:\n                with a:\n                    pass\n"
        self.assertEqual(inspect_source(source, "deep.py")[0].depth, 4)

    def test_structure_audit_measures_factory_methods_separately(self):
        source = (
            "def factory():\n    class Handler:\n        def handle(self):\n            for item in []:\n      "
            "          pass\n    return Handler\n"
        )
        factory, method = inspect_source(source, "factory.py")
        self.assertEqual((factory.code_lines, factory.depth), (3, 0))
        self.assertEqual((method.code_lines, method.depth), (3, 1))

    def test_xlsx_transcripts_preserve_existing_entries_across_sheets(self):
        first, second = Mock(), Mock()
        first.iter_rows.return_value = [("first", "new first"), ("second", "new second")]
        second.iter_rows.return_value = [(None, "third", "new third"), ("third", "do not overwrite")]
        workbook = Mock(worksheets=[first, second])
        mapping = {"first": "existing"}
        files = [Path(name + ".wav") for name in ("first", "second", "third")]
        with patch("openpyxl.load_workbook", return_value=workbook):
            self.assertEqual(voice_workflow.import_xlsx_transcripts(Path("transcripts.xlsx"), files, mapping), 2)
        self.assertEqual(mapping, {"first": "existing", "second": "new second", "third": "new third"})
        workbook.close.assert_called_once()

    def test_voice_download_records_the_build_and_digest_once(self):
        url = "https://example.test/clips.zip?updated=1755551893"
        with tempfile.TemporaryDirectory() as tmp:
            workspace = voice_model.CharacterWorkspace(Path(tmp), "voice")
            workspace.generated.mkdir(parents=True)
            workspace.archive.write_bytes(b"clips")
            config = voice_model.CharacterConfig(url=url)
            self.assertTrue(voice_model.record_source(config, workspace))
            self.assertEqual(
                json.loads(workspace.source_manifest.read_text(encoding="utf-8")),
                {"url": url, "build": "1755551893", "sha256": hashlib.sha256(b"clips").hexdigest(), "bytes": 5},
            )
            self.assertFalse(voice_model.record_source(config, workspace))

    def test_voice_source_manifest_needs_a_fetched_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = voice_model.CharacterWorkspace(Path(tmp), "manual")
            manual = voice_model.CharacterConfig(url=None)
            fetched = voice_model.CharacterConfig(url="https://example.test/clips.zip")
            self.assertFalse(voice_model.record_source(manual, workspace))
            self.assertFalse(voice_model.record_source(fetched, workspace))
            self.assertFalse(workspace.source_manifest.exists())

    def test_voice_download_discards_the_archive_after_extracting(self):
        def fetch(_url, destination):
            destination.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(destination, "w") as archive:
                archive.writestr("clip.wav", b"RIFF")

        with tempfile.TemporaryDirectory() as tmp:
            workspace = voice_model.CharacterWorkspace(Path(tmp), "voice")
            config = voice_model.CharacterConfig(url="https://example.test/clips.zip?updated=1755551893")
            with patch.object(voice_workflow, "download", side_effect=fetch):
                voice_workflow.ensure_sources(config, workspace)
            self.assertTrue((workspace.directory / "voice" / "clip.wav").is_file())
            self.assertFalse(workspace.archive.exists())
            self.assertTrue(workspace.source_manifest.is_file())

    def test_url_preserves_encoded_revision_and_path_without_query(self):
        target = cli_download.parse_url(
            "https://huggingface.co/owner/repo/resolve/release%2Fv1/folder/my%20model.gguf?download=true"
        )
        self.assertEqual(target, cli_download.HubFile("owner/repo", "folder/my model.gguf", "release/v1"))
        with self.assertRaises(ValueError):
            cli_download.parse_url("https://huggingface.co.example/owner/repo/blob/main/model.gguf")

    def test_cli_file_download_forwards_revision(self):
        cases = (
            (["--repo", "owner/repo", "--file", "model.gguf", "--revision", "v1"], "v1"),
            (["--url", "https://huggingface.co/owner/repo/blob/v2/model.gguf"], "v2"),
            (["--url", "https://huggingface.co/owner/repo/blob/v2/model.gguf", "--revision", "v3"], "v3"),
        )
        for args, revision in cases:
            with (
                patch.object(sys, "argv", ["download", *args]),
                patch.object(cli_download, "download_file") as download,
                patch("scripts.shared.consent.ask", return_value=True),
            ):
                cli_download.main()
                self.assertEqual(download.call_args.kwargs["revision"], revision)

    def test_import_does_not_create_download_directory(self):
        with patch("pathlib.Path.mkdir") as mkdir:
            from scripts.download.models import download_catalog

            # - the binding keeps the import from reading as unused, and proves the right module loaded
            self.assertEqual(download_catalog.__name__, "scripts.download.models.download_catalog")
            mkdir.assert_not_called()

    def test_sdk_receives_file_revision(self):
        with (
            CasePaths(__file__).temporary_directory() as folder,
            patch.object(cli_download.project_cfg, "HF_MODELS_DIR", Path(folder)),
            patch("huggingface_hub.hf_hub_download") as download,
        ):
            cli_download.download_file("owner/repo", "model.gguf", revision="v1")
            self.assertEqual(download.call_args.kwargs["revision"], "v1")

    def test_failed_model_download_propagates_error(self):
        with (
            CasePaths(__file__).temporary_directory() as folder,
            patch("huggingface_hub.hf_hub_download", side_effect=RuntimeError("download failed")),
            self.assertRaisesRegex(RuntimeError, "download failed"),
        ):
            cli_download.download_file("owner/repo", "model.gguf", local_dir=Path(folder))

    def test_snapshot_download_uses_destination(self):
        with (
            CasePaths(__file__).temporary_directory() as folder,
            patch("huggingface_hub.snapshot_download") as download,
        ):
            cli_download.download_snapshot("owner/repo", revision="v2", local_dir=Path(folder))
            self.assertEqual(download.call_args.kwargs["local_dir"], str(Path(folder)))
            self.assertEqual(download.call_args.kwargs["revision"], "v2")

    def test_zero_memory_is_known_not_missing(self):
        self.assertEqual(gpu_memory._parse_memory_mb("0 MB"), 0.0)
        self.assertIsNone(gpu_memory._parse_memory_mb("0 unknown"))

    def test_kv_estimate_accounts_for_all_kv_heads(self):
        metadata = {
            "general.architecture": "llama",
            "llama.block_count": 2,
            "llama.attention.head_count_kv": 4,
            "llama.attention.key_length": 128,
            "llama.attention.value_length": 128,
        }
        self.assertEqual(kv_cache_mib(metadata, 1024, 2), 4.0)

    def test_proxy_start_forwards_custom_port(self):
        with (
            patch.object(llamacpp_proxy.llamacpp, "config_argv", return_value=[]),
            patch.object(llamacpp_proxy, "launch_module") as launch,
        ):
            llamacpp_proxy.start(Mock(), port=9988)
            self.assertEqual(launch.call_args.kwargs["extra_args"], ["--port", "9988"])

    def test_failed_llama_readiness_stops_new_process(self):
        process = running_process(pid=1234)
        with (
            CasePaths(__file__).temporary_directory() as folder,
            patch.object(llamacpp.project_cfg, "LOGS_DIR", Path(folder)),
            patch.object(llamacpp, "launch_process", return_value=process),
            patch.object(llamacpp, "LlamaMonitor") as monitor,
            patch.object(llamacpp, "kill_process_tree") as kill,
            patch.object(gpu_selection, "discrete_device_id", return_value="Vulkan0"),
        ):
            monitor.return_value.log_file = Path(folder) / "server.log"
            monitor.return_value.wait_ready.return_value = False
            with self.assertRaises(TimeoutError):
                llamacpp.launch()
            kill.assert_called_once_with(1234)
            process.wait.assert_called_once_with(timeout=10)

    def test_silence_cache_is_not_reused_for_another_source(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            first, second, cache = root / "first.mp3", root / "second.mp3", root / "cache.json"
            first.write_bytes(b"first")
            second.write_bytes(b"second")
            with patch.object(
                split_from_csv.subprocess, "run", return_value=Mock(stderr="silence_start: 0\nsilence_end: 1")
            ) as scan:
                split_from_csv.detect_silences(first, -30, 0.3, cache)
                split_from_csv.detect_silences(first, -30, 0.3, cache)
                self.assertEqual(scan.call_count, 1)
                split_from_csv.detect_silences(second, -30, 0.3, cache)
                self.assertEqual(scan.call_count, 2)

    @unittest.skipUnless(sys.platform == "win32", "Windows terminal quoting")
    def test_terminal_arguments_are_literal_powershell_strings(self):
        with patch.object(launch_util.subprocess, "Popen", return_value=running_process(pid=42)) as spawn:
            launch_util.launch_process(
                ["backend.exe", "a'b $value `text"],
                "test",
                mode=launch_util.ConsoleTerminalLaunchMode.SPLIT_INDEPENDENT,
                log_file="D:/work/repo/log $value.txt",
                report_vram=False,
            )
        self.assertEqual(
            spawn.call_args.args[0][-1],
            "$Host.UI.RawUI.WindowTitle = 'test'; Write-Host 'test'; & 'backend.exe' 'a''b $value `text' 2>&1 | Tee-Object "
            "-FilePath 'D:/work/repo/log $value.txt'",
        )

    def test_proxy_closes_listener_when_serving_fails(self):
        with (
            patch.object(proxy_util, "ExclusiveThreadingHTTPServer") as server,
            patch.object(proxy_util, "print_ready"),
        ):
            server.return_value.__enter__.return_value.serve_forever.side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                proxy_util.serve_proxy(llamacpp_proxy.Handler, "127.0.0.1", 9988, "unused", "test")
            server.return_value.__exit__.assert_called_once()

    def test_the_gateway_accepts_either_loopback_name_on_its_own_port(self):
        # - the page can be opened on localhost or 127.0.0.1; both are this listener
        self.assertTrue(proxy_util.same_workspace_origin("http://localhost:8895", "127.0.0.1:8895"))
        self.assertTrue(proxy_util.same_workspace_origin("http://127.0.0.1:8895", "localhost:8895"))
        self.assertTrue(proxy_util.same_workspace_origin(None, "127.0.0.1:8895"))

    def test_the_gateway_refuses_another_host_or_port(self):
        self.assertFalse(proxy_util.same_workspace_origin("http://other.invalid", "localhost:8895"))
        self.assertFalse(proxy_util.same_workspace_origin("http://localhost:9000", "localhost:8895"))
        self.assertFalse(proxy_util.same_workspace_origin("file:///page.html", "localhost:8895"))


if __name__ == "__main__":
    with timed("shared/shared_contracts"):
        unittest.main()
