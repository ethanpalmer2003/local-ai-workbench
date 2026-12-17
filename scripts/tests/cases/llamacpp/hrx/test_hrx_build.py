"""Build-step subprocess failures and cancellation must not leave owned processes running."""

import hashlib
import io
import json
import sys
import tarfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.benchmarks.llamacpp.hrx.windows import hrx_tensor_probe as probe_module
from scripts.download.frameworks.llamacpp.hrx import build as build_hrx
from scripts.download.frameworks.llamacpp.hrx import fixes as hrx_fixes
from scripts.download.frameworks.llamacpp.hrx import validation as hrx_update_validation
from scripts.shared.platform import api as platform_api
from scripts.tests.shared.model_free import fixture_processes
from scripts.tests.shared.paths import CasePaths, RunPaths
from scripts.tests.shared.process_fixtures import exited_process


class HrxBuildTests(unittest.TestCase):
    def test_rocm_device_lib_fix_is_required_for_every_build(self):
        fix = next(item for item in hrx_fixes._records() if item.identity == "rocm-device-lib-path")
        self.assertEqual(fix.repository, "rocm-systems")
        self.assertTrue(fix.required)

    def test_tensor_probe_source_lives_beside_its_module(self):
        self.assertTrue(Path(probe_module.__file__).with_suffix(".cpp").is_file())

    def test_missing_wkmi_lib_is_fetched_and_hash_checked(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            lib = root / "wkmi.lib"
            pointer = root / "wkmi.lib.dvc"
            pointer.write_text(
                f"outs:\n- md5: {hashlib.md5(b'lib', usedforsecurity=False).hexdigest()}\n  path: wkmi.lib\n",
                encoding="utf-8",
            )
            config = root / "config"
            config.write_text("[core]\nremote = storage\nurl = s3://bucket/prefix\n", encoding="utf-8")
            fetched = SimpleNamespace(read=lambda: b"lib")
            with (
                patch.object(build_hrx, "WKMI_LIB", lib),
                patch.object(build_hrx, "WKMI_POINTER", pointer),
                patch.object(build_hrx, "DVC_CONFIG", config),
                patch.object(build_hrx.urllib.request, "urlopen", return_value=fetched) as urlopen,
            ):
                self.assertEqual(build_hrx.ensure_wkmi(), lib)
            self.assertEqual(lib.read_bytes(), b"lib")
            self.assertIn("bucket.s3.amazonaws.com/prefix/files/md5/", urlopen.call_args.args[0])

    def test_prebuilt_asset_selection_picks_the_first_linux_tarball(self):
        releases = [
            {
                "tag_name": "nightly-1",
                "assets": [
                    {"name": "llama-b1-bin-win-vulkan-x64.zip"},
                    {"name": "llama-gfx11-rocm-nightly-1-ubuntu-rocm-multiarch-x64.tar.gz"},
                ],
            },
            {
                "tag_name": "nightly-2",
                "assets": [{"name": "llama-gfx11-rocm-nightly-2-ubuntu-rocm-multiarch-x64.tar.gz"}],
            },
        ]
        with patch.object(build_hrx.github, "get_json", return_value=releases):
            tag, asset = build_hrx.latest_prebuilt_asset()
        self.assertEqual(tag, "nightly-1")
        self.assertTrue(asset["name"].endswith(".tar.gz"))

    def test_fetch_prebuilt_unpacks_the_candidate_and_records_hashes(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            archive = root / "prebuilt.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                for name, payload in (("llama-server", b"server"), ("libruntime.so.1", b"lib")):
                    info = tarfile.TarInfo(name)
                    info.size = len(payload)
                    info.mode = 0o755
                    tar.addfile(info, io.BytesIO(payload))
            paths = RunPaths(root / "run")
            paths.create()
            asset = {"name": "llama-gfx11-rocm-nightly-1-ubuntu-rocm-multiarch-x64.tar.gz", "size": 123}
            with (
                patch.object(build_hrx, "latest_prebuilt_asset", return_value=("nightly-1", asset)),
                patch.object(build_hrx, "download_asset", return_value=archive),
                patch.object(platform_api, "EXECUTABLE_SUFFIX", ""),
            ):
                candidate, hashes = build_hrx.fetch_prebuilt(paths)
            self.assertTrue((candidate / "llama-server").is_file())
            self.assertEqual(hashes["llama-server"], hashlib.sha256(b"server").hexdigest())
            info = json.loads((paths.artifacts / "prebuilt.json").read_text(encoding="utf-8"))
            self.assertEqual(info["tag"], "nightly-1")

    def test_prebuilt_discovery_requires_an_hrx_device_in_the_log(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            paths = RunPaths(root / "run")
            paths.create()
            candidate = root / "candidate"
            candidate.mkdir()

            def fake_run(name, command, run_paths, env=None):
                (run_paths.logs / "discovery.log").write_text("devices: none\n", encoding="utf-8")

            with (
                patch.object(build_hrx, "run_step", side_effect=fake_run),
                self.assertRaisesRegex(RuntimeError, "no HRX device"),
            ):
                build_hrx.verify_prebuilt_discovery(paths, candidate)

            def listing_run(name, command, run_paths, env=None):
                (run_paths.logs / "discovery.log").write_text("HRX0: AMD Radeon\n", encoding="utf-8")

            with patch.object(build_hrx, "run_step", side_effect=listing_run):
                build_hrx.verify_prebuilt_discovery(paths, candidate)

    def test_the_hrx_launcher_env_names_the_platform_libhsa(self):
        env = build_hrx.base_cfg.LLAMACPP_BUILDS["hrx"].env
        libhsa_path = env["IREE_HAL_AMDGPU_LIBHSA_PATH"] or ""
        self.assertTrue(libhsa_path.endswith(build_hrx.project_cfg.LIBHSA_NAME))
        runtime_env = platform_api.hrx_runtime_environment(build_hrx.base_cfg.LLAMACPP_BUILDS["hrx"].bin_dir)
        for key in runtime_env:
            self.assertIn(key, env)

    def test_failed_installed_validation_restores_previous_runtime(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            runtime = root / "runtime"
            runtime.mkdir()
            (runtime / "runtime.dll").write_bytes(b"old")
            previous = {
                "checkpoint": str(root / "previous"),
                "sha256": {"runtime.dll": hashlib.sha256(b"old").hexdigest()},
            }
            (runtime / "checkpoint.json").write_text(json.dumps(previous), encoding="utf-8")
            paths = RunPaths(root / "unreviewed/run")
            paths.create()
            (paths.temp / "bin").mkdir()
            (paths.temp / "bin/runtime.dll").write_bytes(b"new")
            checks = {"hashes": {"runtime.dll": hashlib.sha256(b"new").hexdigest()}}
            with (
                patch.dict(build_hrx.base_cfg.LLAMACPP_BUILDS, {"hrx": SimpleNamespace(bin_dir=runtime)}),
                patch.object(build_hrx.prepare_hrx, "CHECKPOINT_POINTER", root / "latest.json"),
                patch.object(build_hrx.processes, "llama_server_running", return_value=False),
                patch.object(hrx_update_validation, "verify_candidate_evidence", return_value=checks),
                patch.object(hrx_update_validation, "record_sources"),
                patch.object(build_hrx, "run_step", side_effect=RuntimeError("installed validation failed")),
            ):
                with self.assertRaisesRegex(RuntimeError, "installed validation failed"):
                    build_hrx.install_candidate(paths)
                self.assertEqual((runtime / "runtime.dll").read_bytes(), b"old")
                self.assertEqual(json.loads((runtime / "checkpoint.json").read_text(encoding="utf-8")), previous)

    @fixture_processes()
    def test_failed_step_retains_output_and_reports_log(self):
        with (
            CasePaths(__file__).temporary_directory() as folder,
            patch.object(build_hrx.processes, "assign_process_to_job"),
        ):
            paths = RunPaths(Path(folder))
            paths.create()
            with self.assertRaisesRegex(RuntimeError, "native-check failed \\(7\\)"):
                build_hrx.run_step(
                    "native-check", [sys.executable, "-c", "print('compiler diagnostic'); exit(7)"], paths
                )
            self.assertIn("compiler diagnostic", (paths.logs / "native-check.log").read_text(encoding="utf-8"))

    def test_cancelled_step_stops_owned_process_tree(self):
        process = exited_process(pid=123)
        process.wait.side_effect = [KeyboardInterrupt(), 0]
        with (
            CasePaths(__file__).temporary_directory() as folder,
            patch.object(build_hrx.subprocess, "Popen", return_value=process),
            patch.object(build_hrx.processes, "assign_process_to_job"),
            patch.object(build_hrx.processes, "kill_process_tree") as kill,
        ):
            paths = RunPaths(Path(folder))
            paths.create()
            with self.assertRaises(KeyboardInterrupt):
                build_hrx.run_step("canceled", ["unused"], paths)
            kill.assert_called_once_with(123)


if __name__ == "__main__":
    unittest.main()
