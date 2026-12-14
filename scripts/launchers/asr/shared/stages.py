"""Shared stage load/unload rules for the speech workspace. No HTTP or server imports."""

from scripts.launchers.launcher_profiles import (
    DEFAULT_ASR,
    DEFAULT_LLM,
    DEFAULT_MULTILINGUAL_ASR,
    DEFAULT_MULTILINGUAL_LLM,
    DEFAULT_MULTILINGUAL_TTS,
    DEFAULT_TTS,
)

STAGES = ("asr", "tts", "llm", "image", "comfyui")

# Combination presets: which stages stay resident, plus the default picks applied with them.
#   Only the language combination uses the multilingual defaults. Every other combination,
#   including the regular llm_tts_asr, uses the plain defaults, which resolve through the
#   overlay settings where private picks live.
COMBINATIONS = {
    "language_llm_tts_asr": ("asr", "tts", "llm"),
    "llm_tts_asr": ("asr", "tts", "llm"),
    "llm_tts": ("tts", "llm"),
    "llm_tts_image": ("tts", "llm", "image"),
    "llm_image": ("llm", "image"),
}

_PLAIN_PICKS = {"asr": DEFAULT_ASR.value, "tts": DEFAULT_TTS, "llm": DEFAULT_LLM}

COMBINATION_PICKS = {
    "language_llm_tts_asr": {
        "asr": DEFAULT_MULTILINGUAL_ASR.value,
        "tts": DEFAULT_MULTILINGUAL_TTS,
        "llm": DEFAULT_MULTILINGUAL_LLM,
    },
    "llm_tts_asr": _PLAIN_PICKS,
    "llm_tts": _PLAIN_PICKS,
    "llm_tts_image": _PLAIN_PICKS,
    "llm_image": _PLAIN_PICKS,
}


def combination_picks(name):
    """Default model picks for one combination, as a selection value."""
    if name not in COMBINATIONS:
        choices = ", ".join(COMBINATIONS)
        raise ValueError(f"Unknown combination {name}; choose {choices}")
    return dict(COMBINATION_PICKS[name])


def _available(runtime, stages):
    groups = getattr(runtime.lifecycle, "groups", None)
    if isinstance(groups, dict):
        return tuple(selected for selected in stages if selected in groups)
    return stages


def change(runtime, body, sessions):
    """Apply one load/unload action to a stage or all stages, then answer the lifecycle snapshot."""
    stage, action = body.get("stage"), body.get("action")
    if stage not in (*STAGES, "all") or action not in ("load", "unload"):
        raise ValueError("Choose an ASR, TTS, LLM, image or video stage and load/unload action")
    stages = ("asr", "tts", "llm", "image") if stage == "all" else (stage,)
    stages = _available(runtime, stages)
    if action == "unload" and stage in ("asr", "all"):
        sessions.reset(runtime.controls.engine)
    for selected in stages:
        if action == "load":
            runtime.load(selected)
        else:
            runtime.lifecycle.release(selected)
    return runtime.snapshot()


def apply_combination(runtime, name, sessions):
    """Make the resident stages exactly one combination preset, then answer the lifecycle snapshot."""
    if name not in COMBINATIONS:
        choices = ", ".join(COMBINATIONS)
        raise ValueError(f"Unknown combination {name}; choose {choices}")
    desired = set(COMBINATIONS[name])
    available = set(_available(runtime, STAGES))
    unload = [stage for stage in STAGES if stage in available and stage not in desired]
    if "asr" in unload:
        sessions.reset(runtime.controls.engine)
    for stage in unload:
        runtime.lifecycle.release(stage)
    for stage in STAGES:
        if stage in desired and stage in available:
            runtime.load(stage)
    return runtime.snapshot()
