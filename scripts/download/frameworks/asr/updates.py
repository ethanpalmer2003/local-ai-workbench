"""ASR-only catalog. Component keys match `FRAMEWORKS_DIR/asr` and the model owners."""

from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.download.frameworks.asr import handy, whispercpp
from scripts.download.frameworks.update_shared import UpdateSummary
from scripts.download.frameworks.update_types import ReleaseType, ToolSpec


def install_handy(tool: ToolSpec) -> None:
    """Post-install hook: run the portable setup when the app is missing."""

    handy.install_app()


def install_handy_pending(tool: ToolSpec) -> bool:
    """A current installer still needs its post-install step while the app is absent."""

    return handy.app_missing()


def process_whisper(
    tool: ToolSpec, dest_dir: Path, tmp_dir: Path, check_only: bool, summary: UpdateSummary | None
) -> None:
    """Build the current Whisper Vulkan release through the normal update plan."""

    needed = whispercpp.process(tool, dest_dir, tmp_dir, check_only)
    if summary is not None:
        summary.record(tool, "available" if needed else "current")


TOOLS = [
    ToolSpec(
        "asr/handy/installer",
        "Handy-setup.exe",
        ReleaseType.DATE,
        repo="cjpais/Handy",
        asset_pattern=r"^Handy_.*_x64-setup\.exe$",
        in_use=project_cfg.IS_WINDOWS,
        deferred_reason=(
            None
            if project_cfg.IS_WINDOWS
            else "the portable install runs a Windows setup executable. "
            "Linux ships an AppImage, which has no silent portable install here"
        ),
    ),
    ToolSpec(
        "asr/parakeetcpp/vulkan",
        project_cfg.exe_name("parakeet-cli"),
        ReleaseType.DATE,
        repo="mudler/parakeet.cpp",
        asset_pattern=(
            r"^parakeet-v.*-bin-win-vulkan-x64\.zip$"
            if project_cfg.IS_WINDOWS
            else r"^parakeet-v.*-bin-linux-vulkan-x64\.tar\.gz$"
        ),
    ),
    ToolSpec(
        "asr/parakeetcpp/cpu",
        project_cfg.exe_name("parakeet-cli"),
        ReleaseType.DATE,
        repo="mudler/parakeet.cpp",
        asset_pattern=(
            r"^parakeet-v.*-bin-win-cpu-x64\.zip$"
            if project_cfg.IS_WINDOWS
            else r"^parakeet-v.*-bin-linux-cpu-x64\.tar\.gz$"
        ),
    ),
    # the streaming adapter loads this library in-process. Upstream publishes it as the `lib-win-cpu`
    #   asset on Windows and the `lib-linux-cpu` tarball, which carries libparakeet.so, on Linux
    ToolSpec(
        "asr/parakeetcpp/cpu-stream",
        "parakeet.dll" if project_cfg.IS_WINDOWS else "libparakeet.so",
        ReleaseType.DATE,
        repo="mudler/parakeet.cpp",
        asset_pattern=(
            r"^parakeet-v.*-lib-win-cpu-x64\.zip$"
            if project_cfg.IS_WINDOWS
            else r"^parakeet-v.*-lib-linux-cpu-x64\.tar\.gz$"
        ),
    ),
    ToolSpec(
        "asr/whispercpp/vulkan-build",
        project_cfg.exe_name("whisper-cli"),
        ReleaseType.NATIVE_BUILD,
        repo="ggml-org/whisper.cpp",
        source_checkout="asr/whispercpp/additions",
    ),
    # Official prebuilt packages. Preserve NeMo's bin/lib layout.
    ToolSpec(
        "asr/nemo-speechcpp/vulkan",
        "bin/" + project_cfg.exe_name("nemo-speech"),
        ReleaseType.DATE,
        repo="NVIDIA/NeMo-Speech.cpp",
        asset_pattern=(
            r"^nemo-speech-(?!nightly-)[\d.]+-windows-x86_64-vulkan\.zip$"
            if project_cfg.IS_WINDOWS
            else r"^nemo-speech-(?!nightly-)[\d.]+-linux-x86_64-vulkan\.tar\.gz$"
        ),
    ),
    ToolSpec(
        "asr/speechcpp/vulkan",
        project_cfg.exe_name("speech"),
        ReleaseType.DATE,
        repo="nyosegawa/speech.cpp",
        asset_pattern=(
            r"^speech-[\d.]+-windows-x64-vulkan\.zip$"
            if project_cfg.IS_WINDOWS
            else r"^speech-[\d.]+-linux-x64-vulkan\.zip$"
        ),
    ),
    ToolSpec(
        "asr/funasr/vulkan",
        project_cfg.exe_name("llama-funasr-sensevoice"),
        ReleaseType.DATE,
        repo="modelscope/FunASR",
        asset_pattern=(
            r"^funasr-llamacpp-windows-x64-vulkan\.zip$"
            if project_cfg.IS_WINDOWS
            else r"^funasr-llamacpp-linux-x64-vulkan\.tar\.gz$"
        ),
    ),
]
