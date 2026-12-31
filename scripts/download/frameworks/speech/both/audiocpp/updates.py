"""AudioCpp release catalog entries.

upstream publishes Windows zip assets and Ubuntu x64 tarballs for the Vulkan and ROCm builds.
  The eSpeak NG MSI and MeCab Windows wheel stay Windows-only additions; Linux uses its own packages

If the default Vulkan build fails on this CPU, switch to the portable asset pattern.
the rocblas variant bundles the rocBLAS kernels this GPU needs. The plain -test zip omits them
the project publishes one Windows package. Msiexec unpacks it without installing anything
"""

from pathlib import Path
from typing import Protocol

from scripts.config import project_config as project_cfg
from scripts.download.frameworks import update_shared as shared
from scripts.download.frameworks.speech.both.audiocpp.windows import setup_mecab
from scripts.download.frameworks.update_types import ReleaseType, ToolSpec
from scripts.shared.platform import api as platform_api
from scripts.shared.tables import render_fields

_SPEC = platform_api.target_module("scripts.download.frameworks", "download_specs").AUDIOCPP

TOOLS = [
    ToolSpec(
        "speech/both/audiocpp/vulkan",
        project_cfg.exe_name("audiocpp_server"),
        ReleaseType.DATE,
        repo="0xShug0/audio.cpp",
        asset_pattern=_SPEC["vulkan_asset"],
        in_use=_SPEC["in_use"],
        deferred_reason=_SPEC["deferred_release"],
    ),
    ToolSpec(
        "speech/both/audiocpp/rocm",
        project_cfg.exe_name("audiocpp_server"),
        ReleaseType.DATE,
        repo="0xShug0/audio.cpp",
        asset_pattern=_SPEC["rocm_asset"],
        in_use=_SPEC["in_use"],
        deferred_reason=_SPEC["deferred_release"],
    ),
    ToolSpec(
        "speech/both/audiocpp/additions/espeak-ng",
        _SPEC["espeak_exe"],
        ReleaseType.DATE,
        repo="espeak-ng/espeak-ng",
        asset_pattern=_SPEC["espeak_asset"],
        in_use=_SPEC["additions_in_use"],
        deferred_reason=_SPEC["deferred_espeak"],
    ),
    ToolSpec(
        "speech/both/audiocpp/additions/mecab",
        _SPEC["mecab_exe"],
        ReleaseType.PYPI,
        package="mecab-python3",
        in_use=_SPEC["additions_in_use"],
        deferred_reason=_SPEC["deferred_mecab"],
    ),
]


class MecabBackend(Protocol):
    def latest_wheel(self, package: str) -> tuple[str, str, str]: ...

    def installed_version(self, root: Path) -> str | None: ...

    def install(self, wheel_url: str, root: Path, version: str) -> None: ...


def process_pypi(
    tool: ToolSpec,
    destination: Path,
    temporary: Path,
    check_only: bool,
    summary: shared.UpdateSummary | None,
    *,
    backend: MecabBackend | None = None,
) -> None:
    """Compare a PyPI distribution's newest Windows wheel with the version recorded here."""
    mecab: MecabBackend = setup_mecab if backend is None else backend
    version, wheel, uploaded_at = mecab.latest_wheel(tool.package or "")
    installed = mecab.installed_version(destination)
    print(render_fields((("Local version", installed or "NOT INSTALLED"), ("Latest version", version))))
    needed = installed != version and not shared.release_too_young(tool, uploaded_at)
    if summary is not None:
        summary.record(tool, "available" if needed else "current")
    if not needed:
        print("[INFO] Status: UP TO DATE")
        return
    print("[INFO] Status: UPDATE AVAILABLE")
    if not check_only:
        mecab.install(wheel, destination, version)
        print("[INFO] Status: UPDATED")
