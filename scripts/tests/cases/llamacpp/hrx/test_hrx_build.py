"""Build-step subprocess failures and cancellation must not leave owned processes running."""

import hashlib
import io
import json
import sys
import tarfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from scripts.benchmarks.llamacpp.hrx.windows import hrx_tensor_probe as probe_module
from scripts.download.frameworks.llamacpp.hrx import fixes as hrx_fixes
from scripts.download.frameworks.llamacpp.hrx.windows import build as build_hrx
from scripts.download.frameworks.update_shared import Asset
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
            opened: list[tuple[str, float]] = []

            def opener(url: str, timeout: float) -> SimpleNamespace:
                opened.append((url, timeout))
                return fetched

            self.assertEqual(
                build_hrx._ensure_wkmi(lib_path=lib, pointer_path=pointer, config_path=config, opener=opener), lib
            )
            self.assertEqual(lib.read_bytes(), b"lib")
            self.assertIn("bucket.s3.amazonaws.com/prefix/files/md5/", opened[0][0])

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
        tag, asset = build_hrx._latest_prebuilt_asset(fetch_json=lambda _url, **_kwargs: releases)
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
            asset: Asset = {
                "name": "llama-gfx11-rocm-nightly-1-ubuntu-rocm-multiarch-x64.tar.gz",
                "browser_download_url": "https://example.test/llama.tar.gz",
                "size": 123,
            }
            candidate, hashes = build_hrx._fetch_prebuilt(
                paths, latest=lambda: ("nightly-1", asset), downloader=lambda _asset, _folder: archive, suffix=""
            )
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

            with self.assertRaisesRegex(RuntimeError, "no HRX device"):
                build_hrx._verify_prebuilt_discovery(paths, candidate, runner=fake_run)

            def listing_run(name, command, run_paths, env=None):
                (run_paths.logs / "discovery.log").write_text("HRX0: AMD Radeon\n", encoding="utf-8")

            build_hrx._verify_prebuilt_discovery(paths, candidate, runner=listing_run)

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

            def fail_step(*_args: object, **_kwargs: object) -> None:
                raise RuntimeError("installed validation failed")

            seams = build_hrx.InstallSeams(
                runtime=runtime,
                pointer=root / "latest.json",
                llama_running=lambda: False,
                verify_evidence=lambda _paths: checks,
                record_sources=lambda _paths: None,
                runner=fail_step,
            )
            with self.assertRaisesRegex(RuntimeError, "installed validation failed"):
                build_hrx._install_candidate(paths, seams=seams)
            self.assertEqual((runtime / "runtime.dll").read_bytes(), b"old")
            self.assertEqual(json.loads((runtime / "checkpoint.json").read_text(encoding="utf-8")), previous)

    @fixture_processes()
    def test_failed_step_retains_output_and_reports_log(self):
        with CasePaths(__file__).temporary_directory() as folder:
            paths = RunPaths(Path(folder))
            paths.create()
            with self.assertRaisesRegex(RuntimeError, "native-check failed \\(7\\)"):
                build_hrx._run_step(
                    "native-check",
                    [sys.executable, "-c", "print('compiler diagnostic'); exit(7)"],
                    paths,
                    assign_job=lambda _pid: None,
                )
            self.assertIn("compiler diagnostic", (paths.logs / "native-check.log").read_text(encoding="utf-8"))

    def test_cancelled_step_stops_owned_process_tree(self):
        process = exited_process(pid=123)
        process.wait.side_effect = [KeyboardInterrupt(), 0]
        kills: list[int] = []
        with CasePaths(__file__).temporary_directory() as folder:
            paths = RunPaths(Path(folder))
            paths.create()
            with self.assertRaises(KeyboardInterrupt):
                build_hrx._run_step(
                    "canceled",
                    ["unused"],
                    paths,
                    spawn=lambda *_args, **_kwargs: process,
                    assign_job=lambda _pid: None,
                    kill=lambda pid: kills.append(pid),
                )
            self.assertEqual(kills, [123])


if __name__ == "__main__":
    unittest.main()
