"""Inventory ROCm installs on this machine: location, kind, version, size and project references.

Read-only, on Windows and Linux. Scans the AMD program folder, the data runtime folder, framework
`rocm` folders and the AudioCpp ROCm additions, then reports which of them the project configuration
actually points at.
"""

import argparse
import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.cli import inventory_parser
from scripts.shared.io.sizes import human_size
from scripts.shared.tables import render_table

AMD_ROOT = project_cfg.AMD_ROCM_PROGRAM_ROOT
MARKERS = (
    "amdhip64.dll",
    "amdhip64_7.dll",
    "hipblas.dll",
    "hipblaslt.dll",
    "libhipblaslt.dll",
    "rocblas.dll",
    "libamdhip64.so",
    "libhipblas.so",
    "libhipblaslt.so",
    "librocblas.so",
)
SEARCH_DIRS = ("", "bin", "lib")
VERSION_FILES = (".hipVersion", "bin/.hipVersion")


@dataclass
class Install:
    root: str
    kind: str
    version: str
    size: str
    size_bytes: int
    files: int
    modified: str
    on_path: bool
    used_by: str


def _has_marker(directory: Path) -> bool:
    return any((directory / folder / marker).is_file() for folder in SEARCH_DIRS for marker in MARKERS)


def _is_rocm(root: Path) -> bool:
    return root.is_dir() and _has_marker(root)


def _kind_of(root: Path) -> str:
    if (root / "bin" / project_cfg.exe_name("clang++")).is_file() or (
        root / "lib" / "llvm" / "bin" / project_cfg.exe_name("clang++")
    ).is_file():
        return "sdk install"
    if (root / "BUILD.json").is_file() or (root / ".release_asset").is_file():
        return "bundled build"
    return "runtime libs"


def _marker_version(text: str) -> str:
    """A HIP version marker is either one version line or shell-style HIP_VERSION_* variables."""
    fields: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line:
            key, _, value = line.partition("=")
            fields[key.strip()] = value.strip()
    major, minor = fields.get("HIP_VERSION_MAJOR"), fields.get("HIP_VERSION_MINOR")
    if major and minor:
        return ".".join(part for part in (major, minor, fields.get("HIP_VERSION_PATCH")) if part)
    return next((line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")), "")


def _version_of(root: Path) -> str:
    for relative in VERSION_FILES:
        marker = root / relative
        if marker.is_file():
            text = _marker_version(marker.read_text(encoding="utf-8", errors="replace"))
            if text:
                return text
    build = root / "BUILD.json"
    if build.is_file():
        try:
            payload = json.loads(build.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = None
        value = payload.get("rocm_version") if isinstance(payload, dict) else None
        if value:
            return str(value)
    return root.name


def _size(root: Path) -> tuple[int, int]:
    total, files = 0, 0
    for item in root.rglob("*"):
        try:
            if item.is_file():
                total += item.stat().st_size
                files += 1
        except OSError:
            continue
    return total, files


def _modified(root: Path) -> str:
    try:
        return datetime.fromtimestamp(root.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    except OSError:
        return "-"


def _on_path(root: Path) -> bool:
    entries = {entry.lower().rstrip("\\") for entry in os.environ.get("PATH", "").split(os.pathsep)}
    return str(root).lower() in entries or str(root / "bin").lower() in entries


def _references() -> dict[Path, str]:
    """Project paths that load from a ROCm install, with the component that uses them."""
    return {
        project_cfg.ROCM_SDK_BIN_DIR.parent: "sd.cpp and AudioCpp rocm-release",
        project_cfg.AUDIOCPP_ROCM_DIR: "AudioCpp release zip",
        project_cfg.SDCPP_ROCM_DIR: "sd.cpp runtime folder",
        project_cfg.LLAMACPP_ROCM_LEMONADE_DIR: "llama.cpp rocm-lemonade build",
    }


def _users(root: Path, known: dict[Path, str]) -> str:
    target = root.resolve()
    labels = []
    for path, label in known.items():
        try:
            other = path.resolve()
        except OSError:
            continue
        if target == other or target in other.parents or other in target.parents:
            labels.append(label)
    return ", ".join(dict.fromkeys(labels))


def _framework_candidates() -> list[Path]:
    """Referenced ROCm paths plus the framework `rocm` folders the inventory covers."""
    candidates = [path for path in _references() if path.is_dir()]
    frameworks = project_cfg.FRAMEWORKS_DIR
    if not frameworks.is_dir():
        return candidates
    for folder in sorted(frameworks.iterdir()):
        rocm = folder / "rocm"
        if not rocm.is_dir():
            continue
        if _is_rocm(rocm):
            candidates.append(rocm)
        else:
            candidates.extend(sorted(item for item in rocm.iterdir() if item.is_dir() and _is_rocm(item)))
    return candidates


def _candidate_roots() -> list[Path]:
    candidates: list[Path] = []
    for container in (
        AMD_ROOT,
        project_cfg.ROCM_DIST_DIR.parent,
        project_cfg.AUDIOCPP_FRAMEWORK_DIR / "additions/rocm",
    ):
        if container.is_dir():
            candidates.extend(sorted(item for item in container.iterdir() if item.is_dir()))
    candidates.extend(_framework_candidates())
    seen: set[str] = set()
    unique = []
    for root in candidates:
        key = str(root.resolve()).lower()
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return unique


def _inventory(roots: list[Path], known: dict[Path, str] | None = None, sizes: bool = True) -> list[Install]:
    known = _references() if known is None else known
    found: list[Install] = []
    for root in roots:
        if not _is_rocm(root):
            continue
        total, files = _size(root) if sizes else (0, 0)
        found.append(
            Install(
                root=str(root),
                kind=_kind_of(root),
                version=_version_of(root),
                size=human_size(total) if sizes else "-",
                size_bytes=total,
                files=files,
                modified=_modified(root),
                on_path=_on_path(root),
                used_by=_users(root, known),
            )
        )
    return found


def _print(rows: list[Install]) -> None:
    """only a full SDK needs installing. A backend folder ships its own ROCm runtime and does not."""
    if rows:
        print(
            render_table(
                [
                    [
                        row.root,
                        row.kind,
                        row.version,
                        row.size,
                        str(row.files),
                        "yes" if row.on_path else "-",
                        row.used_by or "-",
                    ]
                    for row in rows
                ],
                ("root", "kind", "version", "size", "files", "path", "used by"),
            )
        )
    total = sum(row.size_bytes for row in rows)
    referenced = [row for row in rows if row.used_by]
    unreferenced = [row for row in rows if not row.used_by]
    sdks = [row for row in rows if row.kind == "sdk install"]
    bundled = [row for row in rows if row.kind != "sdk install"]
    print(
        f"\n{len(sdks)} ROCm SDK(s) and {len(bundled)} backend(s) that bundle ROCm, "
        f"about {total / 1024**3:.1f} GiB in total; "
        f"{len(referenced)} referenced by this project, {len(unreferenced)} with no configured reference"
    )


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    return inventory_parser(__doc__, "Skip walking each tree, for a fast list").parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    rows = _inventory(_candidate_roots(), sizes=not args.no_sizes)
    if args.json:
        print(json.dumps([asdict(row) for row in rows], indent=2))
        return 0
    _print(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
