"""List runs in maintained Markdown stop at the limit. group under headings instead of extending one list.

BASELINE records the longest run each file carried when the limit landed. A baselined file may shrink toward
the limit but never grow past its recorded run. new files get the limit itself.
"""

import re

LIMIT = 5
ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
GENERATED = re.compile(r"(?:^|/)GENERATED-")
BASELINE = {
    ".agents/AGENTS.md": 12,
    ".agents/SKILLS.md": 6,
    ".agents/rules/AUTO-RAG.md": 10,
    ".agents/rules/CHECKS.md": 15,
    ".agents/rules/CODE.md": 24,
    ".agents/rules/FOLDERS.md": 7,
    ".agents/rules/NOTES-CONVENTIONS.md": 21,
    ".agents/rules/windows/DEEPSEEK-HARNESS.md": 8,
    ".agents/rules/windows/HARNESS.md": 6,
    ".agents/skills/custom/docs-writing/SKILL.md": 6,
    ".agents/skills/custom/failure-modes/SKILL.md": 6,
    ".agents/skills/custom/windows/electron-blank-window/SKILL.md": 7,
    ".agents/templates/benchmarks/FEATURE-SPEC-SPEECH-RATE.md": 6,
    ".agents/templates/review/REQUEST.md": 6,
    "README.md": 9,
    "notes/GROUPINGS-INDEX.md": 7,
    "notes/LOCAL-TREE-COUNTS.md": 6,
    "notes/ONBOARDING.md": 8,
    "notes/OPEN-QUESTIONS-RESOLVED.md": 7,
    "notes/asr/ASR-IMPLEMENTATION.md": 6,
    "notes/linux/SETUP-AND-VALIDATION.md": 8,
    "scripts/README.md": 9,
    "scripts/benchmarks/MODEL-COMPARISONS.md": 17,
    "scripts/benchmarks/README.md": 11,
    "scripts/benchmarks/bug_hunt/README.md": 6,
    "scripts/benchmarks/coding_agent/README.md": 9,
    "scripts/benchmarks/inference_engines/LLM-ENGINES.md": 7,
    "scripts/benchmarks/llamacpp/README.md": 11,
    "scripts/benchmarks/media_inputs/comfyui/README.md": 6,
    "scripts/config/README.md": 6,
    "scripts/config/coding_agent/pi/README.md": 6,
    "scripts/config/comfyui/README.md": 8,
    "scripts/config/comfyui/TUNING.md": 7,
    "scripts/config/images/TUNING.md": 14,
    "scripts/config/llamacpp/TUNING.md": 8,
    "scripts/config/llamacpp/windows/HRX.md": 15,
    "scripts/config/models/README.md": 11,
    "scripts/config/notes/DERIVED-OUTPUTS.md": 7,
    "scripts/config/notes/IMAGE-ON-DEMAND.md": 6,
    "scripts/config/notes/INPUTS.md": 13,
    "scripts/config/notes/MODEL-MEMORY.md": 13,
    "scripts/config/notes/SHARED-GPU.md": 6,
    "scripts/config/sdcpp/Q4-MEMORY.md": 9,
    "scripts/config/sdcpp/QUANTIZED.md": 9,
    "scripts/config/sdcpp/README.md": 11,
    "scripts/config/sdcpp/TUNING.md": 10,
    "scripts/config/strata/README.md": 16,
    "scripts/download/frameworks/UPDATES.md": 16,
    "scripts/download/models/METADATA.md": 7,
    "scripts/launchers/PROXIES.md": 10,
    "scripts/launchers/koboldcpp/patches/README.md": 8,
    "scripts/launchers/llamacpp/README.md": 14,
    "scripts/launchers/llamacpp/SPEECH-UI.md": 7,
    "scripts/launchers/shared/README.md": 9,
    "scripts/launchers/speech/asr/MULTIUSE.md": 9,
    "scripts/launchers/speech/asr/NEMOTRON-STREAMING.md": 6,
    "scripts/launchers/speech/asr/PARAKEET.md": 8,
    "scripts/launchers/speech/asr/PRACTICE-MODELS.md": 22,
    "scripts/launchers/speech/asr/PRACTICE-WORKSPACE.md": 8,
    "scripts/launchers/speech/both/audiocpp/ASR-VAD-STREAMING-INTEGRATION.md": 7,
    "scripts/launchers/speech/both/audiocpp/README.md": 8,
    "scripts/launchers/strata/README.md": 7,
    "scripts/launchers/workbench/README.md": 9,
    "scripts/review/PSTACK.md": 7,
    "scripts/review/README.md": 11,
    "scripts/review/SIMILARITY.md": 8,
    "scripts/review/TOOLS.md": 8,
    "scripts/tests/EXECUTION-AND-REPORTING.md": 7,
    "scripts/tests/README.md": 17,
    "scripts/tests/cases/speech/asr/COMPARISON.md": 6,
    "scripts/tests/shared/FIXTURES.md": 10,
    "scripts/tools/README.md": 14,
}


def issues(relative: str, text: str) -> list[str]:
    """One finding per list run past the limit (or the file's shrinking baseline, while it lasts)."""
    if GENERATED.search(relative):
        return []
    allowed = max(LIMIT, BASELINE.get(relative, 0))
    found = []
    run = 0
    start = 0
    in_fence = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            run = 0
            continue
        if not in_fence and ITEM.match(line):
            if run == 0:
                start = number
            run += 1
            if run == allowed + 1:
                found.append(
                    f"{relative}:{start}: list run exceeds {allowed} items; group under headings instead of extending it"
                )
        elif not in_fence and line[:1] in (" ", "\t") and line.strip():
            continue
        else:
            run = 0
    return found
