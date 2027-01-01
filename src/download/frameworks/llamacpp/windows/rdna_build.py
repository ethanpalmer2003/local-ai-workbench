"""Build ggml-org/llama.cpp layered with the stew675 RDNA-boosts patch stack.

Pending build-time estimate: `python -m src.download.frameworks.llamacpp.windows.rdna_estimate`.
Can be run standalone:
    python -m src.download.frameworks.llamacpp.windows.rdna_build
or imported by another CLI.
"""

import argparse
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from src.config import project_config as project_cfg
from src.config.trash import archive_path
from src.download.frameworks.llamacpp import rdna_release
from src.shared.platform.executables import which_executable
from src.shared.platform.windows import paths as windows_paths
from src.shared.progress import progress
from src.shared.tables import render_table


@dataclass(frozen=True)
class RdnaSourceConfig:
    upstream_repo_url: str = "https://github.com/ggml-org/llama.cpp.git"
    branch_name: str = "rdna-boosts"

    frameworks_dir: Path = Path(project_cfg.FRAMEWORKS_DIR)
    additions_dir: Path = frameworks_dir / "llamacpp" / "additions"
    src_dir: Path = frameworks_dir / "llamacpp" / "source"
    boosts_dir: Path = additions_dir / "llama-cpp-rdna-boosts"
    sccache_dir: Path = additions_dir / "sccache" / "cache"


@dataclass(frozen=True)
class BuildDefaults:
    gpu_target: str = "gfx1101"
    rocm_path: str = str(project_cfg.ROCM_DIST_DIR)
    rc_compiler: str = str(windows_paths.tool_paths().rc_exe)
    jobs: int = 12
    skip_patch_setup: bool = False


RDNA_SOURCE = RdnaSourceConfig()
BUILD_DEFAULTS = BuildDefaults()


class UpdateError(Exception):
    pass


@dataclass
class ExtraPR:
    """A GitHub PR to layer on top, e.g. jadidbourbaki/llama.cpp#7.

    The repository is named "owner/repo".
    """

    repo: str
    number: int

    @classmethod
    def parse(cls, spec: str) -> "ExtraPR":
        m = re.match(r"https://github\.com/([^/]+/[^/]+)/pull/(\d+)", spec)
        if m:
            return cls(repo=m.group(1), number=int(m.group(2)))
        m = re.match(r"([^/]+/[^#]+)#(\d+)", spec)
        if m:
            return cls(repo=m.group(1), number=int(m.group(2)))
        raise UpdateError(f"Can't parse PR spec: {spec!r} (want 'owner/repo#123' or a PR URL)")


def _run_git(args: list[str], cwd: Path, check: bool = True) -> subprocess.CompletedProcess[str]:
    print("> git " + " ".join(args))
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if result.stdout.strip():
        print(result.stdout.strip())
    if check and result.returncode != 0:
        raise UpdateError(f"git {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result


def _cherry_pick_in_progress(src_dir: Path) -> bool:
    return (src_dir / ".git" / "CHERRY_PICK_HEAD").exists()


def _am_in_progress(src_dir: Path) -> bool:
    return (src_dir / ".git" / "rebase-apply").exists()


def _discover_rdna_patches(boosts_dir: Path) -> list[Path]:
    patches_dir = boosts_dir / "patches"
    if not patches_dir.exists():
        return []
    return sorted(patches_dir.glob("*.patch"))


def _get_baseline_commit(boosts_dir: Path) -> str:
    payload = json.loads((boosts_dir / "release.json").read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object")
    base = payload["base"]
    if not isinstance(base, str):
        raise ValueError("Expected a string baseline commit")
    return base


def _apply_patch_one(src_dir: Path, patch_file: Path) -> tuple[bool, str]:
    result = subprocess.run(["git", "am", str(patch_file)], cwd=src_dir, capture_output=True, text=True)
    if result.returncode == 0:
        return True, ""
    subprocess.run(["git", "am", "--abort"], cwd=src_dir, capture_output=True, text=True)
    reason = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "git am failed"
    return False, reason


def _cherry_pick_one(src_dir: Path, ref: str) -> tuple[bool, str]:
    result = subprocess.run(["git", "cherry-pick", ref], cwd=src_dir, capture_output=True, text=True)
    if result.returncode == 0:
        return True, ""
    subprocess.run(["git", "cherry-pick", "--abort"], cwd=src_dir, capture_output=True, text=True)
    reason = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "cherry-pick failed"
    return False, reason


def _apply_patch_files(src_dir: Path, patches: list[Path], label: str, skipped: list[tuple[str, str]]) -> int:
    applied = 0
    for patch in patches:
        ok, reason = _apply_patch_one(src_dir, patch)
        if ok:
            applied += 1
        else:
            print(f"  [INFO] SKIPPED {patch.name} ({label}): {reason}")
            skipped.append((patch.name, reason))
    return applied


def _cherry_pick_refs(src_dir: Path, refs: list[str], label: str, skipped: list[tuple[str, str]]) -> int:
    applied = 0
    for ref in refs:
        ok, reason = _cherry_pick_one(src_dir, ref)
        if ok:
            applied += 1
        else:
            print(f"  [INFO] SKIPPED {ref} ({label}): {reason}")
            skipped.append((ref, reason))
    return applied


def _setup_rdna_source(
    src_dir: Path,
    explicit_patches: list[str] | None,
    extra_prs: list[ExtraPR],
    source: RdnaSourceConfig = RDNA_SOURCE,
    *,
    allow_fresh: bool = False,
) -> list[tuple[str, str]]:
    """the patch set comes from a release tarball, so a build records the tag it applied instead of.

    whatever the branch held
    when it ran.
    """
    boosts_dir = source.boosts_dir

    temporary = project_cfg.component("shared").cache_dir / "framework_updates"
    temporary.mkdir(parents=True, exist_ok=True)
    rdna_release.ensure(boosts_dir, temporary, allow_fresh=allow_fresh)

    baseline_commit = _get_baseline_commit(boosts_dir)

    if not src_dir.exists():
        print(f"[INFO] Cloning {source.upstream_repo_url} -> {src_dir}")
        _run_git(["clone", source.upstream_repo_url, str(src_dir)], cwd=src_dir.parent)
    else:
        print(f"[INFO] Reusing existing checkout: {src_dir}")
        _run_git(["fetch", "origin"], cwd=src_dir)

    if _cherry_pick_in_progress(src_dir) or _am_in_progress(src_dir):
        raise UpdateError(f"A cherry-pick or git am is still in progress in {src_dir}. Resolve or abort it first.")

    print(f"[INFO] Checking out baseline {baseline_commit}")
    _run_git(["checkout", baseline_commit], cwd=src_dir)
    _run_git(["checkout", "-B", source.branch_name], cwd=src_dir)

    all_patches = _discover_rdna_patches(boosts_dir)
    patches_to_apply = []

    if explicit_patches:
        unmatched: list[str] = []
        for ep in explicit_patches:
            matches = [p for p in all_patches if ep in p.name]
            if matches:
                patches_to_apply.extend(matches)
            else:
                unmatched.append(ep)
        patches_to_apply = sorted(set(patches_to_apply))
        if unmatched:
            print(render_table([[name] for name in unmatched], ("no patch found matching",)))
        print(f"[INFO] Applying {len(patches_to_apply)} explicitly-requested patch(es)")
    else:
        patches_to_apply = all_patches
        print(f"[INFO] Discovered {len(patches_to_apply)} rdna-boosts patch(es)")

    skipped: list[tuple[str, str]] = []
    applied = _apply_patch_files(src_dir, patches_to_apply, label="rdna-boosts", skipped=skipped)
    print(f"[INFO] Applied {applied}/{len(patches_to_apply)} rdna-boosts patch(es)")

    for pr in progress(extra_prs, "extra PR"):
        pr_repo_url = f"https://github.com/{pr.repo}.git"
        local_branch = f"pr-{pr.repo.replace('/', '-')}-{pr.number}"
        _run_git(["fetch", pr_repo_url, f"pull/{pr.number}/head:{local_branch}"], cwd=src_dir)
        merge_base = _run_git(["merge-base", "HEAD", local_branch], cwd=src_dir).stdout.strip()
        commits = _run_git(["rev-list", "--reverse", f"{merge_base}..{local_branch}"], cwd=src_dir).stdout.split()
        if not commits:
            print(f"  [INFO] no new commits in {pr.repo}#{pr.number}, skipping")
            continue
        pr_applied = _cherry_pick_refs(src_dir, commits, label=f"{pr.repo}#{pr.number}", skipped=skipped)
        print(f"  [INFO] applied {pr_applied}/{len(commits)} commit(s) from {pr.repo}#{pr.number}")

    return skipped


def _build_rdna(
    src_dir: Path,
    rocm_path: Path,
    gpu_target: str,
    extra_cmake_args: list[str],
    jobs: int | None,
    defaults: BuildDefaults = BUILD_DEFAULTS,
    source: RdnaSourceConfig = RDNA_SOURCE,
) -> None:
    """the link step embeds a manifest and calls mt.exe, which ships beside rc.exe rather than on PATH.

    GGML_HIP_ROCWMMA_FATTN is intentionally NOT passed: upstream removed the
      rocWMMA FA kernel (PR #26046) as obsolete. Fattn-mma-f16.cuh supersedes
      it on all relevant AMD hardware, so the flag is a no-op
    """
    build_dir = src_dir / "build"
    if not (build_dir / "build.ninja").exists():
        print(f"[INFO] Archiving old build dir: {build_dir}")
        archive_path(build_dir, src_dir)
    else:
        print(f"[INFO] Reusing existing build directory: {build_dir}")

    llvm_path = rocm_path / "lib" / "llvm"
    env = os.environ.copy()

    env["HIP_PATH"] = str(rocm_path)
    env["LLVM_PATH"] = str(llvm_path)
    env["HIP_PLATFORM"] = "amd"
    sdk_bin = Path(defaults.rc_compiler).parent
    env["PATH"] = os.pathsep.join([str(rocm_path / "bin"), str(llvm_path / "bin"), str(sdk_bin), env.get("PATH", "")])
    env["SCCACHE_DIR"] = str(source.sccache_dir)

    configure_cmd = [
        "cmake",
        "-S",
        ".",
        "-B",
        "build",
        "-G",
        "Ninja",
        f"-DGPU_TARGETS={gpu_target}",
        "-DGGML_HIP=ON",
        f"-DCMAKE_C_COMPILER={llvm_path / 'bin' / project_cfg.exe_name('amdclang')}",
        f"-DCMAKE_CXX_COMPILER={llvm_path / 'bin' / project_cfg.exe_name('amdclang++')}",
    ]
    configure_cmd.extend([f"-DCMAKE_RC_COMPILER={defaults.rc_compiler}", f"-DCMAKE_MT={sdk_bin / 'mt.exe'}"])
    configure_cmd.append("-DCMAKE_BUILD_TYPE=Release")

    configure_cmd.extend(extra_cmake_args)

    if which_executable("sccache"):
        print("[INFO] Found sccache in PATH; enabling compiler caching.")
        configure_cmd.extend(["-DCMAKE_C_COMPILER_LAUNCHER=sccache", "-DCMAKE_CXX_COMPILER_LAUNCHER=sccache"])

    print("Configuring:\n  " + " ".join(configure_cmd))
    subprocess.run(configure_cmd, cwd=src_dir, env=env, check=True)

    build_cmd = ["cmake", "--build", "build"] + (["-j", str(jobs)] if jobs else ["-j"])
    print("Building:\n  " + " ".join(build_cmd))
    subprocess.run(build_cmd, cwd=src_dir, env=env, check=True)

    print("\n[INFO] Build complete.")
    print("[INFO] --spec-type: runtime flag only")


def _add_arguments(parser: argparse.ArgumentParser | argparse._ArgumentGroup) -> None:
    parser.add_argument(
        "--build-llamacpp-rdna",
        action="store_true",
        help="build ggml-org/llama.cpp + stew675 RDNA patches instead of the normal update loop",
    )
    parser.add_argument(
        "--rdna-dir", default=str(RDNA_SOURCE.src_dir), help="checkout/build directory (default: %(default)s)"
    )
    parser.add_argument("--rocm-path", default=BUILD_DEFAULTS.rocm_path, help="ROCm install dir (default: %(default)s)")
    parser.add_argument(
        "--gpu-target",
        default=BUILD_DEFAULTS.gpu_target,
        help="GPU_TARGETS value for cmake (default: %(default)s, RDNA3/7800 XT)",
    )
    parser.add_argument(
        "--cmake-arg",
        action="append",
        default=[],
        metavar="-DFOO=BAR",
        help="extra cmake define, repeatable, e.g. --cmake-arg=-DGGML_NATIVE=OFF",
    )
    parser.add_argument(
        "--patches",
        action="append",
        default=[],
        metavar="0001,0003",
        help="exact patch file substrings to apply via git am instead of auto-discovering all .patch files "
        "(comma-separated, "
        "repeatable)",
    )
    parser.add_argument(
        "--extra-pr",
        action="append",
        default=[],
        metavar="owner/repo#123",
        help="extra GitHub PR to cherry-pick on top, repeatable (also accepts a PR URL)",
    )
    parser.add_argument(
        "--skip-patch-setup",
        action=argparse.BooleanOptionalAction,
        default=BUILD_DEFAULTS.skip_patch_setup,
        help="skip clone/patch step and just (re)build the existing checkout",
    )
    parser.add_argument(
        "--jobs", "-j", type=int, default=BUILD_DEFAULTS.jobs, help="parallel build jobs (default: %(default)s)"
    )
    parser.add_argument(
        "--latest", action="store_true", help="take the newest rdna-boosts patch release, ignoring the cooldown window"
    )


def _build_state(src_dir: Path, args: argparse.Namespace) -> tuple[dict[str, object], list[str], list[ExtraPR]]:
    explicit_patches: list[str] = [p for spec in args.patches for p in spec.split(",") if p]
    extra_prs = [ExtraPR.parse(spec) for spec in args.extra_pr]
    return {"patches": explicit_patches, "extra_pr": args.extra_pr, "boosts_commit": ""}, explicit_patches, extra_prs


def _git_commit(cwd: Path, ref: str) -> str:
    return subprocess.run(["git", "rev-parse", ref], cwd=cwd, capture_output=True, text=True).stdout.strip()


def _wants_setup(
    args: argparse.Namespace,
    src_dir: Path,
    boosts_dir: Path,
    state_file: Path,
    extra_prs: list[ExtraPR],
    current_state: dict[str, object],
) -> bool:
    """Patch setup runs unless the checkout is missing, forced, or already matches its state file."""
    if not src_dir.exists():
        if args.skip_patch_setup:
            print(f"[NEXT] missing dir '{src_dir}': forcing git setup")
        return True
    if args.skip_patch_setup or extra_prs or not boosts_dir.exists():
        return not args.skip_patch_setup
    _run_git(["fetch", "origin"], cwd=boosts_dir)
    current_state["boosts_commit"] = _git_commit(boosts_dir, "origin/main")
    if not state_file.exists():
        return True
    try:
        unchanged = json.loads(state_file.read_text(encoding="utf-8")) == current_state
    except (OSError, json.JSONDecodeError):
        return True
    if unchanged:
        print("[INFO] no upstream changes; patch setup skipped")
    return not unchanged


def _report_skipped(skipped: list[tuple[str, str]]) -> None:
    if not skipped:
        return
    print(f"\n{len(skipped)} patch(es)/commit(s) skipped (didn't apply cleanly):")
    print(render_table([[ref, reason] for ref, reason in skipped], ("ref", "reason")))
    print("[NEXT] apply manually as needed")


def _run(args: argparse.Namespace) -> None:
    """Save state after successful setup."""
    src_dir = Path(args.rdna_dir)
    boosts_dir = RDNA_SOURCE.boosts_dir
    state_file = src_dir / ".build_state.json"
    current_state, explicit_patches, extra_prs = _build_state(src_dir, args)

    skipped: list[tuple[str, str]] = []
    if _wants_setup(args, src_dir, boosts_dir, state_file, extra_prs, current_state):
        skipped = _setup_rdna_source(src_dir, explicit_patches or None, extra_prs, allow_fresh=args.latest)
        if boosts_dir.exists():
            current_state["boosts_commit"] = _git_commit(boosts_dir, "HEAD")
            state_file.write_text(json.dumps(current_state))
    else:
        print("[INFO] Skipping git setup/patch step; building as-is.")

    _build_rdna(
        src_dir=src_dir,
        rocm_path=Path(args.rocm_path),
        gpu_target=args.gpu_target,
        extra_cmake_args=args.cmake_arg,
        jobs=args.jobs,
    )

    _report_skipped(skipped)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _add_arguments(parser)
    args = parser.parse_args()
    try:
        _run(args)
    except UpdateError as e:
        print(f"[FAIL] ERROR: {e}")
        raise SystemExit(1) from None
    print("\n=== COMPLETE ===")


if __name__ == "__main__":
    main()
