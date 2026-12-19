"""ASR-only catalog. Component keys match `FRAMEWORKS_DIR/asr` and the model owners.

the streaming adapter loads the platform native library in-process from the matching target asset
Official prebuilt packages. Preserve NeMo's bin/lib layout.
"""

from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.download.frameworks.speech.asr import whispercpp
from scripts.download.frameworks.update_shared import UpdateSummary
from scripts.download.frameworks.update_types import ReleaseType, ToolSpec
from scripts.shared.platform import api as platform_api

_SPEC = platform_api.target_module("scripts.download.frameworks", "download_specs").ASR


def process_whisper(
    tool: ToolSpec, dest_dir: Path, tmp_dir: Path, check_only: bool, summary: UpdateSummary | None
) -> None:
    """Build the current Whisper Vulkan release through the normal update plan."""

    needed = whispercpp.process(tool, dest_dir, tmp_dir, check_only)
    if summary is not None:
        summary.record(tool, "available" if needed else "current")


TOOLS = [
    ToolSpec(
        "speech/asr/parakeetcpp/vulkan",
        project_cfg.exe_name("parakeet-cli"),
        ReleaseType.DATE,
        repo="mudler/parakeet.cpp",
        asset_pattern=_SPEC["parakeet_vulkan"],
    ),
    ToolSpec(
        "speech/asr/parakeetcpp/cpu",
        project_cfg.exe_name("parakeet-cli"),
        ReleaseType.DATE,
        repo="mudler/parakeet.cpp",
        asset_pattern=_SPEC["parakeet_cpu"],
    ),
    ToolSpec(
        "speech/asr/parakeetcpp/cpu-stream",
        _SPEC["parakeet_stream_exe"],
        ReleaseType.DATE,
        repo="mudler/parakeet.cpp",
        asset_pattern=_SPEC["parakeet_stream"],
    ),
    ToolSpec(
        "speech/asr/whispercpp/vulkan-build",
        project_cfg.exe_name("whisper-cli"),
        ReleaseType.NATIVE_BUILD,
        repo="ggml-org/whisper.cpp",
        source_checkout="speech/asr/whispercpp/additions",
    ),
    ToolSpec(
        "speech/asr/nemo-speechcpp/vulkan",
        "bin/" + project_cfg.exe_name("nemo-speech"),
        ReleaseType.DATE,
        repo="NVIDIA/NeMo-Speech.cpp",
        asset_pattern=_SPEC["nemo"],
    ),
    ToolSpec(
        "speech/asr/speechcpp/vulkan",
        project_cfg.exe_name("speech"),
        ReleaseType.DATE,
        repo="nyosegawa/speech.cpp",
        asset_pattern=_SPEC["speech"],
    ),
    ToolSpec(
        "speech/asr/funasr/vulkan",
        project_cfg.exe_name("llama-funasr-sensevoice"),
        ReleaseType.DATE,
        repo="modelscope/FunASR",
        asset_pattern=_SPEC["funasr"],
    ),
]
