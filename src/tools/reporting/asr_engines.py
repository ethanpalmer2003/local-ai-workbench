"""Render the ASR engine inventory, file profiles and coverage ledger as one page."""

from pathlib import Path

from src.benchmarks.speech.asr import coverage as coverage_module
from src.config import launcher_profiles as profile_cfg
from src.config import project_config as project_cfg
from src.config.speech.asr import file_profiles
from src.launchers.speech.asr.shared import practice_asr
from src.shared.io.generated_page import metadata_lines, page_arguments, publish

OUTPUT = project_cfg.GENERATED_ASR_ENGINES_PAGE
REFERENCES = (
    "References: [AudioCpp ASR](https://github.com/0xShug0/audio.cpp/blob/main/docs/asr.md), "
    "[VAD models](https://github.com/0xShug0/audio.cpp/blob/main/docs/speech_analysis.md), "
    "[NeMo](https://github.com/NVIDIA/NeMo-Speech.cpp/blob/main/docs/cli.md), "
    "[speech.cpp](https://github.com/nyosegawa/speech.cpp/blob/main/docs/models/qwen3-asr.md), "
    "[Whisper](https://github.com/ggml-org/whisper.cpp#voice-activity-detection-vad), "
    "[Parakeet](https://github.com/mudler/parakeet.cpp)."
)


def _cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("; ", ", ")


def _render() -> str:
    lines = [
        "# ASR engines",
        "",
        *metadata_lines(
            "src.tools.reporting.asr_engines",
            "List ASR engine startup choices, file profiles and coverage ledger.",
            f"`{project_cfg.repo_relative(Path(profile_cfg.__file__))}`, "
            f"`{project_cfg.repo_relative(Path(file_profiles.__file__))}` and "
            f"`{project_cfg.repo_relative(Path(coverage_module.__file__))}`.",
        ),
        "",
        "## Startup choices",
        "",
        "| Engine | Framework | Model |",
        "| --- | --- | --- |",
    ]
    for row in practice_asr.definitions():
        lines.append(f"| `{row['id']}` | {_cell(row['framework'])} | {_cell(row['label'])} |")
    lines += [
        "",
        "## File profiles",
        "",
        "Weights are owned by the model catalog.",
        "",
        "| Engine | Component | Modes | Streaming kind |",
        "| --- | --- | --- | --- |",
    ]
    for key, profile in file_profiles.ASR_FILE_PROFILES.items():
        modes = ", ".join(profile.modes)
        lines.append(f"| `{key}` | `{profile.component}` | {_cell(modes)} | {_cell(profile.streaming_kind)} |")
    lines += [
        "",
        "## Coverage and capabilities",
        "",
        "| Engine | Recognition group | VAD support or local state | Runner | Status | Detail |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in coverage_module.coverage():
        lines.append(
            f"| `{row['engine']}` | {_cell(row['capability'])} | {_cell(row['vad'])} | "
            f"{_cell(row['runner'])} | {_cell(row['status'])} | {_cell(row['detail'])} |"
        )
    lines += [
        "",
        f"{len(practice_asr.definitions())} startup choices, {len(file_profiles.ASR_FILE_PROFILES)} file profiles, "
        f"{len(coverage_module.coverage())} coverage rows, {len(profile_cfg.AsrStartupEngine)} startup enum values.",
        "",
        REFERENCES,
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = page_arguments(__doc__, argv)
    return publish(OUTPUT, _render(), args.check, "src.tools.reporting.asr_engines")


if __name__ == "__main__":
    raise SystemExit(main())
