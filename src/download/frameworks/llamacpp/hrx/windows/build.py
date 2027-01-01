"""Merge, incrementally build, validate and optionally install HRX with rollback.

the Linux prebuilt route: upstream HRX is developed on Linux and publishes nightly tarballs
  from the fork, flat layout with bundled ROCm libraries. The source chain below stays Windows-only
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.benchmarks.llamacpp.hrx.windows import hrx_tensor_probe
from src.benchmarks.shared import provenance
from src.benchmarks.shared.paths import RunPaths, dated_run
from src.config import launcher_base as base_cfg
from src.config import project_config as project_cfg
from src.download.frameworks import github
from src.download.frameworks import update_shared as shared
from src.download.frameworks.framework_catalog import hrx_tools
from src.download.frameworks.llamacpp.hrx import fixes
from src.download.frameworks.llamacpp.hrx import prepare as prepare_hrx
from src.download.frameworks.llamacpp.hrx.windows import validation as hrx_update_validation
from src.download.frameworks.windows import native_build
from src.shared import processes
from src.shared.io.sizes import human_size
from src.shared.platform import api as platform_api
from src.shared.platform.executables import which_executable

HRX_ROOT = project_cfg.component("hrx").framework_dir
PREBUILT_REPO = "AMD-Ecosystem/llama.cpp"
_SPEC = platform_api.target_module("src.download.frameworks", "download_specs").LLAMACPP
PREBUILT_ASSET = re.compile(_SPEC["hrx_prebuilt"])
WKMI_LIB = HRX_ROOT / "rocm-systems/shared/amdgpu-windows-interop/wkmi/win/lib/wkmi.lib"
WKMI_POINTER = WKMI_LIB.parent / "wkmi.lib.dvc"
DVC_CONFIG = HRX_ROOT / "rocm-systems/.dvc/config"


def _ensure_wkmi(
    *,
    lib_path: Path | None = None,
    pointer_path: Path | None = None,
    config_path: Path | None = None,
    opener: Callable[..., Any] | None = None,
) -> Path:
    """Fetch wkmi.lib from the anonymous DVC remote the rocm-systems checkout names, hash-checked."""
    target = WKMI_LIB if lib_path is None else lib_path
    pointer_path = WKMI_POINTER if pointer_path is None else pointer_path
    config_path = DVC_CONFIG if config_path is None else config_path
    open_url = urllib.request.urlopen if opener is None else opener
    pointer = pointer_path.read_text(encoding="utf-8")
    digest_match = re.search(r"md5: ([0-9a-f]{32})", pointer)
    remote_match = re.search(r"url = s3://([^/\s]+)/(\S+)", config_path.read_text(encoding="utf-8"))
    if digest_match is None or remote_match is None:
        raise RuntimeError(f"Cannot read the wkmi DVC pointer or remote: {pointer_path}, {config_path}")
    digest = digest_match.group(1)
    if target.is_file() and hashlib.md5(target.read_bytes(), usedforsecurity=False).hexdigest() == digest:
        return target
    remote = remote_match.groups()
    url = f"https://{remote[0]}.s3.amazonaws.com/{remote[1]}/files/md5/{digest[:2]}/{digest[2:]}"
    data = open_url(url, timeout=60).read()
    if hashlib.md5(data, usedforsecurity=False).hexdigest() != digest:
        raise RuntimeError(f"wkmi.lib from {url} does not match its DVC pointer md5 {digest}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    print(f"[OK] fetched wkmi.lib from {url}", flush=True)
    return target


def _run_step(
    name: str,
    command: list[str],
    paths: RunPaths,
    env: dict[str, str] | None = None,
    *,
    spawn: Callable[..., Any] | None = None,
    assign_job: Callable[[int], Any] | None = None,
    kill: Callable[[int], Any] | None = None,
) -> None:
    launcher = subprocess.Popen if spawn is None else spawn
    assign = processes.assign_process_to_job if assign_job is None else assign_job
    killer = processes.kill_process_tree if kill is None else kill
    started = time.monotonic()
    log = paths.logs / f"{name}.log"
    print(f"[BUILD] {name} -> {log}", flush=True)
    with log.open("w", encoding="utf-8") as stream:
        process = launcher(command, cwd=project_cfg.BASE_DIR, env=env, stdout=stream, stderr=subprocess.STDOUT)
        try:
            assign(process.pid)
            while True:
                try:
                    code = process.wait(timeout=20)
                    break
                except subprocess.TimeoutExpired:
                    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                    print(
                        f"[BUILD] {name}: {time.monotonic() - started:.0f}s; {lines[-1] if lines else 'running'}",
                        flush=True,
                    )
        except BaseException:
            killer(process.pid)
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=10)
            raise
    if code:
        raise RuntimeError(f"{name} failed ({code}); see {log}")
    print(f"[OK] {name}: {time.monotonic() - started:.1f}s", flush=True)


def _stale_cache_message(directory: Path) -> str | None:
    """A cache recorded under another path makes CMake refuse to _configure. Name the fix."""
    cache = directory / "CMakeCache.txt"
    if not cache.is_file():
        return None
    match = re.search(
        r"^CMAKE_CACHEFILE_DIR:INTERNAL=(.+)$", cache.read_text(encoding="utf-8", errors="replace"), re.MULTILINE
    )
    recorded = match.group(1).strip().replace("\\", "/") if match else ""
    if recorded and Path(recorded).resolve() != directory.resolve():
        return f"Build cache in {directory} was created at {recorded}; remove that directory to rebuild here."
    return None


MIN_CMAKE = (4, 2)


def _cmake_path() -> str:
    """The installed CMake. A Windows HRX build needs 4.2 or newer for short object names."""
    executable = which_executable("cmake")
    if executable is None:
        raise RuntimeError("CMake is not on PATH; install 4.2 or newer before building HRX")
    version = subprocess.run([executable, "--version"], capture_output=True, text=True, check=True).stdout
    match = re.search(r"(\d+)\.(\d+)", version)
    if not match or (int(match.group(1)), int(match.group(2))) < MIN_CMAKE:
        raise RuntimeError(f"{version.splitlines()[0]} is too old; HRX on Windows needs CMake 4.2 or newer")
    return executable


def _configured(cache: Path) -> bool:
    """True when the HRX cache carries the options the current upstream requires."""
    if not cache.is_file():
        return False
    text = cache.read_text(encoding="utf-8", errors="replace")
    return all(
        re.search(rf"^{name}:[A-Z]+=ON$", text, re.MULTILINE)
        for name in ("LOOM_TARGET_VM", "LOOM_TARGET_ARCH_VM", "AMDF_BUILD")
    )


def _configure_llamacpp(cmake: str, paths: RunPaths) -> None:
    """Configure the HRX-backed llama.cpp tree against the staged runtime, without the web UI.

    the API benchmark serves no web UI, and the asset
    check needs files this checkout lacks
    """
    staged = HRX_ROOT / "install" / "hrx"
    _run_step(
        "llamacpp-_configure",
        [
            cmake,
            "-S",
            str(HRX_ROOT / "llama.cpp"),
            "-B",
            str(HRX_ROOT / "build" / "llamacpp"),
            f"-DPython3_EXECUTABLE={sys.executable}",
            f"-DCMAKE_PREFIX_PATH={staged}",
            f"-DCMAKE_PROJECT_INCLUDE={Path(__file__).resolve().parent.parent / 'packages.cmake'}",
            f"-Dhrx_DIR={staged / 'lib' / 'cmake' / 'hrx'}",
            f"-Dloomc_DIR={staged / 'lib' / 'cmake' / 'loomc'}",
            f"-DGGML_HRX_LOOM_LINK={HRX_ROOT / 'build/hrx/loom/src/loom/tools/loom-link/Release/loom-link.exe'}",
            f"-DGGML_HRX_LOOM_FORMAT={HRX_ROOT / 'build/hrx/loom/src/loom/tools/loom-format/Release/loom-format.exe'}",
            "-DGGML_HRX=ON",
            "-DLLAMA_BUILD_UI=OFF",
            "-DLLAMA_USE_PREBUILT_UI=OFF",
        ],
        paths,
        native_build.visual_studio_environment(),
    )


def _configure(cmake: str, paths: RunPaths) -> None:
    """Configure the HRX tree as the current upstream expects, inside the Visual Studio environment."""
    _run_step(
        "hrx-_configure",
        [
            cmake,
            "-S",
            str(HRX_ROOT / "hrx-system"),
            "-B",
            str(HRX_ROOT / "build/hrx"),
            "-DLOOM_TARGET_VM=ON",
            "-DLOOM_TARGET_ARCH_VM=ON",
            "-DAMDF_BUILD=ON",
            f"-DCMAKE_INSTALL_PREFIX={HRX_ROOT / 'install' / 'hrx'}",
            f"-DIREE_ROCM_PATH={project_cfg.ROCM_SDK_BIN_DIR.parent}",
            f"-DPython3_EXECUTABLE={sys.executable}",
        ],
        paths,
        native_build.visual_studio_environment(),
    )


def _latest_prebuilt_asset(*, fetch_json: Callable[..., Any] | None = None) -> tuple[str, shared.Asset]:
    getter = github.get_json if fetch_json is None else fetch_json
    releases = getter(f"{github.API}/repos/{PREBUILT_REPO}/releases", params={"per_page": "10"})
    for release in releases:
        asset = shared.matching_asset(release, PREBUILT_ASSET.pattern)
        if asset is not None:
            return str(release.get("tag_name", "")), asset
    raise RuntimeError(
        f"No HRX prebuilt asset matching {PREBUILT_ASSET.pattern} in the latest {PREBUILT_REPO} releases"
    )


def _fetch_prebuilt(
    paths: RunPaths,
    *,
    latest: Callable[[], tuple[str, shared.Asset]] | None = None,
    downloader: Callable[..., Any] | None = None,
    suffix: str | None = None,
) -> tuple[Path, dict[str, str]]:
    """Download the upstream HRX Linux tarball and unpack it as the candidate runtime."""
    lister = _latest_prebuilt_asset if latest is None else latest
    fetch_asset = shared.download_asset if downloader is None else downloader
    extension = platform_api.EXECUTABLE_SUFFIX if suffix is None else suffix
    tag, asset = lister()
    print(f"[BUILD] hrx-prebuilt: {asset['name']} ({human_size(int(asset.get('size', 0)))})", flush=True)
    archive = fetch_asset(asset, paths.temp)
    candidate = paths.temp / "prebuilt"
    candidate.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(candidate, filter="data")
    server = candidate / project_cfg.exe_name("llama-server", extension)
    if not server.is_file():
        raise RuntimeError(f"HRX prebuilt tarball did not install {server.name} at its root")
    hashes = {}
    for path in sorted(candidate.iterdir()):
        if path.is_file():
            with path.open("rb") as stream:
                hashes[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    info = {"asset": asset["name"], "tag": tag, "sha256": hashes}
    (paths.artifacts / "prebuilt.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    print(f"[OK] HRX prebuilt candidate unpacked: {candidate}", flush=True)
    return candidate, hashes


def _verify_prebuilt_discovery(paths: RunPaths, candidate: Path, *, runner: Callable[..., Any] | None = None) -> None:
    step = _run_step if runner is None else runner
    env = os.environ.copy()
    env.update(platform_api.hrx_runtime_environment(candidate, env))
    env["ROCR_VISIBLE_DEVICES"] = "1"
    step("discovery", [str(candidate / project_cfg.exe_name("llama-server")), "--list-devices"], paths, env)
    log = (paths.logs / "discovery.log").read_text(encoding="utf-8", errors="replace")
    if "HRX" not in log:
        raise RuntimeError(f"HRX discovery listed no HRX device; see {paths.logs / 'discovery.log'}")


def _build(paths: RunPaths, jobs: int) -> None:
    """every step runs inside the Visual Studio environment: a _configure re-run needs cl and ml64.

    Current upstream's descriptor generators consume this file without a reliable VS build-order edge.
    """
    _ensure_wkmi()
    if fixes.ensure():
        raise RuntimeError("An HRX fix from the registry could not be applied; see the messages above")
    for name in ("rocr", "hrx", "llamacpp"):
        directory = HRX_ROOT / "build" / name
        if message := _stale_cache_message(directory):
            raise RuntimeError(message)
        if not directory.is_dir():
            raise RuntimeError(f"{directory} is not _configured; see the HRX note in UPDATES.md")
    cmake = _cmake_path()
    if not _configured(HRX_ROOT / "build/hrx/CMakeCache.txt"):
        _configure(cmake, paths)
    _configure_llamacpp(cmake, paths)

    def compile_targets(directory: str, targets: list[str]) -> list[str]:
        return [
            cmake,
            "--build",
            str(HRX_ROOT / "build" / directory),
            "--config",
            "Release",
            "--target",
            *targets,
            "--parallel",
            str(jobs),
        ]

    env = native_build.visual_studio_environment()
    _run_step("rocr-build", compile_targets("rocr", ["hsa-runtime64"]), paths, env)
    _run_step(
        "hrx-contracts", compile_targets("hrx", ["loom_target_arch_amdgpu_contracts_contract_tables_gen"]), paths, env
    )
    _run_step(
        "hrx-build",
        compile_targets(
            "hrx",
            [
                "hrx",
                "loomc_shared",
                "libhrx_tools_hrx-info",
                "loom_tools_loom-format_loom-format",
                "loom_tools_loom-link_loom-link",
            ],
        ),
        paths,
        env,
    )
    _run_step(
        "hrx-stage",
        [cmake, "--install", str(HRX_ROOT / "build/hrx"), "--config", "Release", "--component", "HrxPublicDist"],
        paths,
        env,
    )
    _run_step("llama-build", compile_targets("llamacpp", ["llama-server", "llama-cli", "test-backend-ops"]), paths, env)


def _merge_sources(paths: RunPaths) -> None:
    for tool in hrx_tools():
        source = project_cfg.framework_install_dir(tool.name)
        repository = fixes.repository_for(source)
        if repository is not None and fixes.revert(repository):
            raise RuntimeError(f"Could not revert local registry fixes before merging {source}")
        command = ["git", "-C", str(source)]
        status = subprocess.check_output([*command, "status", "--porcelain"], text=True).strip()
        if status:
            raise RuntimeError(f"Preserve and commit local changes before merging {source}:\n{status}")
        _run_step(f"fetch-{source.name}", [*command, "fetch", "origin", tool.branch], paths)
        _run_step(f"merge-{source.name}", [*command, "merge", "--no-edit", "--no-stat", "origin/" + tool.branch], paths)


def _stage_candidate(paths: RunPaths) -> Path:
    """Reuse the installed probe only if the tracked source beside the benchmark module is missing."""
    candidate = paths.temp / "bin"
    probe_source = Path(hrx_tensor_probe.__file__).with_suffix(".cpp")
    if not probe_source.is_file():
        built = HRX_ROOT / "runtime/hrx-tensor-probe.exe"
        if not built.is_file():
            raise RuntimeError(f"Tensor probe source and installed probe are both missing: {probe_source}")
        print(f"[WARN] tensor probe source is missing; reusing {built}", flush=True)
        candidate.mkdir(parents=True, exist_ok=True)
        shutil.copy2(built, candidate / built.name)
    else:
        hrx_tensor_probe.build(candidate)
    checkpoint = json.loads((HRX_ROOT / "runtime/checkpoint.json").read_text(encoding="utf-8"))
    if not isinstance(checkpoint, dict):
        raise ValueError("Expected a JSON object")
    special = {
        "hrx.dll": HRX_ROOT / "build/hrx/libhrx/src/libhrx/Release/hrx.dll",
        "loomc.dll": HRX_ROOT / "build/hrx/loom/binding/c/Release/loomc.dll",
        "hsa-runtime64.dll": HRX_ROOT / "build/rocr/rocr/runtime/Release/hsa-runtime64.dll",
    }
    for name in checkpoint["sha256"]:
        if name != "hrx-tensor-probe.exe":
            source = special[name] if name in special else HRX_ROOT / "build/llamacpp/bin/Release" / name
            shutil.copy2(source, candidate / name)
    for source in (
        HRX_ROOT / "build/llamacpp/bin/Release/test-backend-ops.exe",
        HRX_ROOT / "build/hrx/libhrx/tools/Release/hrx-info.exe",
    ):
        shutil.copy2(source, candidate / source.name)
    hashes = {}
    for name in checkpoint["sha256"]:
        with (candidate / name).open("rb") as stream:
            hashes[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    (paths.artifacts / "candidate-binaries.json").write_text(json.dumps(hashes, indent=2) + "\n", encoding="utf-8")
    return candidate


@dataclass(frozen=True)
class InstallSeams:
    runtime: Path | None = None
    pointer: Path | None = None
    llama_running: Callable[[], bool] | None = None
    verify_evidence: Callable[[RunPaths], dict[str, Any]] | None = None
    record_sources: Callable[[RunPaths], None] | None = None
    runner: Callable[..., None] | None = None


def _install_candidate(paths: RunPaths, *, seams: InstallSeams | None = None) -> Path:
    active = InstallSeams() if seams is None else seams
    verify_evidence = (
        hrx_update_validation.verify_candidate_evidence if active.verify_evidence is None else active.verify_evidence
    )
    record_sources = hrx_update_validation.record_sources if active.record_sources is None else active.record_sources
    step = _run_step if active.runner is None else active.runner
    checks = verify_evidence(paths)
    record_sources(paths)
    runtime = base_cfg.LLAMACPP_BUILDS["hrx"].bin_dir if active.runtime is None else active.runtime
    previous = json.loads((runtime / "checkpoint.json").read_text(encoding="utf-8"))
    if not isinstance(previous, dict):
        raise ValueError("Expected a JSON object")
    prepare_hrx.verify_hashes(runtime, previous["sha256"])
    verified = paths.root.parent.parent / "verified" / paths.root.name
    if verified.exists():
        raise FileExistsError(f"Preserve the existing checkpoint; choose a new run directory: {verified}")
    verified.mkdir(parents=True)
    shutil.copytree(paths.artifacts, verified / "artifacts")
    shutil.copytree(paths.logs, verified / "logs")
    backup = verified / "temp/previous-runtime"
    backup.parent.mkdir(parents=True)
    shutil.copytree(runtime, backup)
    binaries = verified / "temp/bin"
    binaries.mkdir()
    for name in checks["hashes"]:
        shutil.copy2(paths.temp / "bin" / name, binaries / name)
    (verified / "artifacts/binaries.json").write_text(json.dumps(checks["hashes"], indent=2), encoding="utf-8")
    (verified / "artifacts/previous-checkpoint.json").write_text(json.dumps(previous, indent=2), encoding="utf-8")
    try:
        prepare_hrx.install_checkpoint(
            verified, runtime=runtime, pointer=active.pointer, llama_running=active.llama_running
        )
        verified_paths = RunPaths(verified)
        step(
            "installed-performance",
            [sys.executable, "-m", "src.benchmarks.llamacpp.hrx.hrx_performance", "--runtime", str(runtime)],
            verified_paths,
        )
        installed = hrx_update_validation.verify_installed_runtime(verified_paths)
    except BaseException:
        prepare_hrx.restore_backup(backup, runtime=runtime, pointer=active.pointer, llama_running=active.llama_running)
        raise
    _write_checkpoint_report(verified_paths)
    print(f"[OK] Installed HRX checkpoint: {verified}; decode {installed['speeds']}", flush=True)
    return verified


def _write_checkpoint_report(paths: RunPaths) -> None:
    installed = json.loads((paths.artifacts / "installed-validation.json").read_text(encoding="utf-8"))
    previous = json.loads((paths.artifacts / "previous-checkpoint.json").read_text(encoding="utf-8"))
    paths.write_report(
        {
            "name": "HRX runtime update",
            "category": "probes",
            "status": "passed",
            "reasoning": "Six CPU-reference operators, normal/chunked tensors, exact code tokens/text, chat, installed "
            "binary hashes and generation passed. Previous runtime retained for rollback; ports clear. "
            "Validation covers short validation requests at 8K/f16 KV; other models and larger contexts remain "
            "unverified.",
            "installed": installed,
            "previous_checkpoint": previous,
            "provenance": provenance.block(
                subject="HRX runtime update",
                config={"previous_checkpoint": previous},
                frameworks=[provenance.framework_state("llamacpp")],
                models=[],
            ),
        }
    )


def _prebuilt_main(paths: RunPaths, args: argparse.Namespace) -> None:
    if args.validate_only:
        raise RuntimeError("--validate-only stages the Windows source build. Linux uses the prebuilt fetch flow")
    if args.merge or args.with_fixes:
        print("[INFO] prebuilt ignores source merge/fixes", flush=True)
    candidate, hashes = _fetch_prebuilt(paths)
    _verify_prebuilt_discovery(paths, candidate)
    _run_step(
        "performance",
        [sys.executable, "-m", "src.benchmarks.llamacpp.hrx.hrx_performance", "--runtime", str(candidate)],
        paths,
    )
    if args.install:
        prepare_hrx.install_runtime(candidate, hashes, paths.root)
        print(f"[OK] Installed HRX prebuilt runtime from {candidate}", flush=True)
    else:
        print("[NEXT] Use --install to install the validated prebuilt runtime.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, help="Evidence directory. Defaults to a fresh HRX update run.")
    parser.add_argument(
        "--validate-only", action="store_true", help="Stage and fully validate the existing build outputs"
    )
    parser.add_argument(
        "--merge", action="store_true", help="Fetch and merge upstream, stopping on dirty checkouts or conflicts"
    )
    parser.add_argument(
        "--with-fixes",
        action="store_true",
        help="Apply the local HRX fix registry after merging. every build applies applicable registry fixes.",
    )
    parser.add_argument("--install", action="store_true", help="Run full correctness checks and install with rollback")
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    if args.merge and args.validate_only:
        parser.error("--merge requires rebuilding; omit --validate-only")
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    if processes.llama_server_running():
        raise RuntimeError("A _configured llama-server is running; stop or confirm session safety before proceeding")
    run_dir = (
        args.run_dir.resolve()
        if args.run_dir
        else dated_run(project_cfg.TEST_OUTPUT_DIR / "probes/hrx_updates/unreviewed")
    )
    paths = RunPaths(run_dir)
    paths.create()
    if platform_api.target_module("src.download.frameworks", "download_specs").HRX_PREBUILT:
        _prebuilt_main(paths, args)
        return
    if args.merge:
        _merge_sources(paths)
        if args.with_fixes:
            if fixes.ensure():
                raise RuntimeError("A required HRX fix could not be applied; see the messages above")
        else:
            print("[INFO] HRX fixes apply during the build", flush=True)
    if not args.validate_only:
        _build(paths, args.jobs)
    candidate = _stage_candidate(paths)
    env = os.environ.copy()
    env.update(
        ROCR_VISIBLE_DEVICES="1", ROCR_USE_PM4="1", IREE_HAL_AMDGPU_LIBHSA_PATH=str(candidate / "hsa-runtime64.dll")
    )
    env.pop("HSA_OVERRIDE_GFX_VERSION", None)
    _run_step("discovery", [str(candidate / "hrx-info.exe"), "--device=gpu:0"], paths, env)
    _run_step(
        "performance",
        [sys.executable, "-m", "src.benchmarks.llamacpp.hrx.hrx_performance", "--runtime", str(candidate)],
        paths,
    )

    hrx_update_validation.validate_candidate(paths)
    hrx_update_validation.record_sources(paths)
    print(f"[OK] Full candidate validation passed: {candidate}", flush=True)
    if args.install:
        _install_candidate(paths)
    else:
        print("[NEXT] Use --install to install after validation with automatic rollback.", flush=True)


if __name__ == "__main__":
    main()
