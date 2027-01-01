"""Version sources, downloads and extraction for host build prerequisites."""

import json
import os
import re
import subprocess
import tarfile
import tempfile
import zipfile
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Protocol
from urllib.parse import unquote

import requests

from src.config import project_config as project_cfg
from src.config.shared.adoption import COOLDOWN_DAYS, aged_pypi_version, within_cooldown
from src.shared.platform import api as platform_api
from src.shared.platform.executables import which_executable
from src.shared.platform.windows import paths as windows_paths

VERSION = re.compile(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:\.(\d+))?")
VULKAN_VERSIONS_URL = "https://vulkan.lunarg.com/sdk/versions.json"
THEROCK_INDEX_URL = "https://stable.repo.amd.com/rocm/core/tarball/"
VS_CHANNEL_URL = "https://aka.ms/vs/17/release/channel"
VS_BOOTSTRAPPER_URL = "https://aka.ms/vs/17/release/vs_buildtools.exe"
THEROCK_FILES = re.compile(r"const files = (\[.*?\]);", re.DOTALL)
UBUNTU_ROCM_PACKAGES = (
    "hipcc",
    "libamdhip64-dev",
    "libhipcub-dev",
    "librocprim-dev",
    "libhipblaslt-dev",
    "libhipblas-dev",
    "librocblas-dev",
)
CommandRunner = Callable[[list[str]], tuple[int, str]]


class HttpResponse(Protocol):
    """The response surface the prerequisite source helpers read."""

    @property
    def headers(self) -> Mapping[str, str]: ...

    @property
    def text(self) -> str: ...

    def raise_for_status(self) -> None: ...

    def json(self) -> object: ...

    def iter_content(self, chunk_size: int) -> Iterable[bytes]: ...


def current_utc() -> datetime:
    return datetime.now(UTC)


def _run(command: list[str]) -> tuple[int, str]:
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=900)
    except (OSError, subprocess.SubprocessError) as error:
        return 1, str(error)
    return result.returncode, (result.stdout or "") + (result.stderr or "")


@dataclass(frozen=True)
class SourceRuntime:
    """Collaborators and roots one prerequisite check or update reads."""

    target: str = platform_api.TARGET
    data_dir: Path = project_cfg.DATA_DIR
    tool_bin_dir: Path = project_cfg.TOOL_BIN_DIR
    get: Callable[..., HttpResponse] = requests.get
    head: Callable[..., HttpResponse] = requests.head
    run: CommandRunner = _run
    which: Callable[[str], str | None] = which_executable
    now: Callable[[], datetime] = current_utc
    machine: str = os.uname().machine if hasattr(os, "uname") else "x86_64"


def exe_name(name: str, target: str) -> str:
    return f"{name}.exe" if target == "windows" else name


def version_tuple(text: str) -> tuple[int, int, int, int] | None:
    match = VERSION.search(text.lstrip("v"))
    if not match:
        return None
    parts = [int(group) for group in match.groups() if group is not None]
    while len(parts) < 4:
        parts.append(0)
    return (parts[0], parts[1], parts[2], parts[3])


def version_display(text: str) -> str | None:
    match = VERSION.search(text.lstrip("v"))
    return match.group(0) if match else None


def _headers(response: HttpResponse) -> Mapping[str, str]:
    return response.headers


def _latest_json(url: str, runtime: SourceRuntime, timeout: int = 20) -> object | None:
    try:
        response = runtime.get(url, timeout=timeout)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError, TypeError):
        return None


def pypi_latest(package: str, runtime: SourceRuntime) -> str | None:
    payload = _latest_json(f"https://pypi.org/pypi/{package}/json", runtime, timeout=15)
    return aged_pypi_version(payload, COOLDOWN_DAYS, now=runtime.now())


def _pypi_wheel_url(package: str, version: str, runtime: SourceRuntime) -> str | None:
    payload = _latest_json(f"https://pypi.org/pypi/{package}/json", runtime, timeout=30)
    if not isinstance(payload, Mapping):
        return None
    releases = payload.get("releases")
    if not isinstance(releases, Mapping):
        return None
    files = releases.get(version)
    if not isinstance(files, list):
        return None
    if runtime.target == "windows":
        suffix = "win_amd64" if runtime.machine in {"x86_64", "AMD64"} else "win_arm64"
    else:
        suffix = "x86_64" if runtime.machine in {"x86_64", "amd64"} else "aarch64"
    urls: list[str] = []
    for item in files:
        if not isinstance(item, Mapping):
            continue
        filename = item.get("filename")
        url = item.get("url")
        if isinstance(filename, str) and isinstance(url, str) and filename.endswith(".whl"):
            if suffix in filename:
                return url
            urls.append(url)
    return urls[0] if urls else None


def _download(url: str, destination: Path, runtime: SourceRuntime) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        response = runtime.get(url, timeout=900, stream=True)
        response.raise_for_status()
        chunks = response.iter_content(chunk_size=1024 * 1024)
        with destination.open("wb") as handle:
            for chunk in chunks:
                if chunk:
                    handle.write(chunk)
    except (requests.RequestException, OSError, AttributeError) as error:
        raise RuntimeError(f"Download failed for {url}: {error}") from error


def _extract_wheel_binary(archive: Path, executable: str, folder: Path) -> Path:
    with zipfile.ZipFile(archive) as bundle:
        member = next(
            (item for item in bundle.infolist() if not item.is_dir() and Path(item.filename).name == executable), None
        )
        if member is None:
            raise RuntimeError(f"{archive.name} has no {executable}")
        target = Path(tempfile.mkdtemp(prefix=".prerequisite-", dir=folder)) / executable
        target.write_bytes(bundle.read(member))
    platform_api.make_executable(target)
    return target


def _extract_wheel_data(archive: Path, destination: Path) -> None:
    """Install wheel data payloads such as CMake modules beside the binary directory."""
    with zipfile.ZipFile(archive) as bundle:
        for item in bundle.infolist():
            if item.is_dir() or "/data/" not in item.filename:
                continue
            relative = item.filename.split("/data/", 1)[1]
            if not relative.startswith(("share/", "bin/")) or ".." in Path(relative).parts:
                continue
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(bundle.read(item))


def install_pypi_binary(package: str, executable: str, version: str, runtime: SourceRuntime) -> tuple[int, str]:
    """Install one console binary from the platform wheel of a PyPI release."""
    target_name = exe_name(executable, runtime.target)
    url = _pypi_wheel_url(package, version, runtime)
    if url is None:
        return 1, f"{package} {version} has no wheel for {runtime.target}"
    runtime.tool_bin_dir.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix=".prerequisite-", dir=runtime.tool_bin_dir) as folder:
            archive = Path(folder) / "package.whl"
            _download(url, archive, runtime)
            binary = _extract_wheel_binary(archive, target_name, Path(folder))
            _extract_wheel_data(archive, runtime.tool_bin_dir.parent)
            code, output = runtime.run([str(binary), "--version"])
            if code != 0:
                return code, output
            destination = runtime.tool_bin_dir / target_name
            os.replace(binary, destination)
            platform_api.make_executable(destination)
        return 0, output
    except (OSError, RuntimeError, requests.RequestException, zipfile.BadZipFile) as error:
        return 1, f"{package} update failed: {error}"


def vulkan_download_url(version: str, target: str) -> str:
    if target == "windows":
        return f"https://sdk.lunarg.com/sdk/download/{version}/windows/vulkansdk-windows-X64-{version}.exe"
    return f"https://sdk.lunarg.com/sdk/download/{version}/linux/vulkansdk-linux-x86_64-{version}.tar.xz"


def _head_stamp(url: str, runtime: SourceRuntime) -> str | datetime | None:
    try:
        response = runtime.head(url, timeout=30, allow_redirects=True)
        response.raise_for_status()
        stamp = _headers(response).get("last-modified") or _headers(response).get("Last-Modified")
    except requests.RequestException:
        return None
    if not isinstance(stamp, str):
        return None
    try:
        return parsedate_to_datetime(stamp)
    except (TypeError, ValueError):
        return None


def vulkan_latest(runtime: SourceRuntime) -> str | None:
    payload = _latest_json(VULKAN_VERSIONS_URL, runtime, timeout=20)
    raw = payload if isinstance(payload, list) else []
    versions = [item for item in raw if isinstance(item, str) and version_tuple(item) is not None]
    for version in sorted(versions, key=lambda item: version_tuple(item) or (0, 0, 0, 0), reverse=True):
        stamp = _head_stamp(vulkan_download_url(version, runtime.target), runtime)
        if not within_cooldown(stamp, COOLDOWN_DAYS, now=runtime.now()):
            return version
    return None


def _find_vulkan_root(root: Path) -> Path | None:
    for candidate in (root, *sorted(path for path in root.rglob("bin/glslc") if path.is_file())):
        if candidate.name == "glslc":
            return candidate.parent.parent
        if (candidate / "bin/glslc").is_file():
            return candidate
    return None


def install_vulkan(version: str, runtime: SourceRuntime) -> tuple[int, str]:
    """Install the aged LunarG Vulkan SDK under the platform data directory."""
    parent = runtime.data_dir / runtime.target / "VulkanSDK"
    destination = parent / version
    parent.mkdir(parents=True, exist_ok=True)
    url = vulkan_download_url(version, runtime.target)
    try:
        with tempfile.TemporaryDirectory(prefix=".vulkan-", dir=parent) as folder:
            work = Path(folder)
            if runtime.target == "windows":
                installer = work / "vulkansdk.exe"
                _download(url, installer, runtime)
                command = [
                    str(installer),
                    "--root",
                    str(parent),
                    "--accept-licenses",
                    "--default-answer",
                    "--confirm-command",
                    "install",
                ]
                return runtime.run(command)
            archive = work / f"vulkansdk-{version}.tar.xz"
            _download(url, archive, runtime)
            with tarfile.open(archive) as bundle:
                bundle.extractall(work / "extract", filter="data")
            root = _find_vulkan_root(work / "extract")
            if root is None:
                return 1, f"Vulkan SDK {version} archive has no bin/glslc"
            if destination.exists():
                return 1, f"Vulkan SDK {version} is already installed at {destination}"
            root.replace(destination)
        return 0, f"Installed Vulkan SDK {version} at {destination}"
    except (OSError, RuntimeError, requests.RequestException, tarfile.TarError) as error:
        return 1, f"Vulkan SDK update failed: {error}"


@dataclass(frozen=True)
class TheRockRelease:
    """One eligible TheRock tarball release and where it lives."""

    version: str
    name: str
    url: str
    mtime: float


def therock_releases(runtime: SourceRuntime) -> list[TheRockRelease]:
    try:
        response = runtime.get(THEROCK_INDEX_URL, timeout=30)
        response.raise_for_status()
        text = response.text
    except requests.RequestException:
        return []
    match = THEROCK_FILES.search(text)
    if match is None:
        return []
    try:
        entries = json.loads(match.group(1))
    except ValueError:
        return []
    pattern = re.compile(rf"^therock-dist-{re.escape(runtime.target)}-gfx110X-all-(\d+(?:\.\d+)*)\.tar\.gz$")
    releases: list[TheRockRelease] = []
    if not isinstance(entries, list):
        return []
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        name = entry.get("name")
        mtime = entry.get("mtime")
        if not isinstance(name, str) or not isinstance(mtime, (int, float)):
            continue
        found = pattern.fullmatch(name)
        if found is None:
            continue
        releases.append(
            TheRockRelease(version=found.group(1), name=name, url=f"{THEROCK_INDEX_URL}{name}", mtime=float(mtime))
        )
    return sorted(releases, key=lambda item: version_tuple(item.version) or (0, 0, 0, 0), reverse=True)


def therock_latest(runtime: SourceRuntime) -> TheRockRelease | None:
    for release in therock_releases(runtime):
        stamp = datetime.fromtimestamp(release.mtime, UTC)
        if not within_cooldown(stamp, COOLDOWN_DAYS, now=runtime.now()):
            return release
    return None


def therock_version(root: Path) -> str | None:
    marker = root / ".info" / "version"
    if marker.is_file():
        try:
            text = marker.read_text(encoding="utf-8").strip()
        except OSError:
            text = ""
        if text and version_tuple(text) is not None:
            return text
    match = re.search(r"gfx110X-all-(\d+(?:\.\d+)*)", root.name)
    return match.group(1) if match else None


def install_therock(release: TheRockRelease, runtime: SourceRuntime) -> tuple[int, str]:
    """Download and unpack the TheRock ROCm tarball under the platform ROCm folder."""
    parent = runtime.data_dir / runtime.target / "ROCm"
    destination = parent / Path(release.name).name.removesuffix(".tar.gz")
    parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix=".therock-", dir=parent) as folder:
            work = Path(folder)
            archive = work / release.name
            _download(release.url, archive, runtime)
            extracted = work / "extract"
            with tarfile.open(archive) as bundle:
                bundle.extractall(extracted, filter="data")
            children = [child for child in extracted.iterdir() if child.is_dir()]
            root = children[0] if len(children) == 1 else extracted
            if destination.exists():
                return 1, f"TheRock ROCm {release.version} is already installed at {destination}"
            root.replace(destination)
        return 0, f"Installed TheRock ROCm {release.version} at {destination}"
    except (OSError, RuntimeError, requests.RequestException, tarfile.TarError) as error:
        return 1, f"TheRock ROCm update failed: {error}"


def ubuntu_rocm_urls(output: str) -> list[str]:
    """The package URLs apt-get --print-uris prints for the Ubuntu ROCm set."""
    urls: list[str] = []
    for line in output.splitlines():
        if not line.startswith("'"):
            continue
        parts = line.split("'")
        if len(parts) > 1 and parts[1].startswith(("http://", "https://")):
            urls.append(parts[1])
    return urls


def install_ubuntu_rocm(version: str, runtime: SourceRuntime) -> tuple[int, str]:
    """Download and unpack the Ubuntu ROCm packages into the platform data prefix."""
    if runtime.target != "linux":
        return 1, "Ubuntu ROCm packages are Linux-only"
    command = ["apt-get", "--print-uris", "-y", "--no-install-recommends", "install", *UBUNTU_ROCM_PACKAGES]
    code, output = runtime.run(command)
    if code != 0:
        return code, output
    urls = ubuntu_rocm_urls(output)
    if not urls:
        return 1, "apt-get returned no Ubuntu ROCm package URLs"
    parent = runtime.data_dir / "linux" / "ROCm" / "ubuntu"
    root = parent / "prefix"
    parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix=".rocm-apt-", dir=parent) as folder:
            work = Path(folder)
            for url in urls:
                name = unquote(url.rsplit("/", 1)[-1])
                archive = work / name
                _download(url, archive, runtime)
                unpacked, message = runtime.run(["dpkg-deb", "-x", str(archive), str(root)])
                if unpacked != 0:
                    return unpacked, f"dpkg-deb -x {name} failed: {message.strip()}"
        marker = root / "usr" / ".info" / "version"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(f"{version}\n", encoding="utf-8")
        return 0, f"Installed Ubuntu ROCm {version} at {root / 'usr'}"
    except (OSError, RuntimeError, requests.RequestException) as error:
        return 1, f"Ubuntu ROCm update failed: {error}"


def visual_studio_latest(runtime: SourceRuntime) -> str | None:
    if runtime.target != "windows":
        return None
    payload = _latest_json(VS_CHANNEL_URL, runtime, timeout=20)
    if not isinstance(payload, Mapping):
        return None
    info = payload.get("info")
    version = info.get("productDisplayVersion") if isinstance(info, Mapping) else None
    if not isinstance(version, str) or version_tuple(version) is None:
        return None
    stamp = _head_stamp(VS_BOOTSTRAPPER_URL, runtime)
    if within_cooldown(stamp, COOLDOWN_DAYS, now=runtime.now()):
        return None
    return version


def visual_studio_update(version: str, runtime: SourceRuntime) -> tuple[int, str]:
    """Run the Visual Studio Build Tools bootstrapper with the C++ and Windows SDK components."""
    if runtime.target != "windows":
        return 1, "Visual Studio Build Tools are Windows-only"
    try:
        with tempfile.TemporaryDirectory(prefix=".vs-buildtools-") as folder:
            installer = Path(folder) / "vs_buildtools.exe"
            install_path = windows_paths.VS_BUILDTOOLS_PATH
            _download(VS_BOOTSTRAPPER_URL, installer, runtime)
            command = [
                str(installer),
                "--quiet",
                "--wait",
                "--norestart",
                "--nocache",
                "--installPath",
                install_path,
                "--add",
                "Microsoft.VisualStudio.Workload.VCTools",
                "--add",
                "Microsoft.VisualStudio.Component.Windows11SDK.26100",
                "--includeRecommended",
            ]
            return runtime.run(command)
    except (OSError, RuntimeError, requests.RequestException) as error:
        return 1, f"Visual Studio Build Tools {version} update failed: {error}"
