"""Shared stage load/unload rules for the speech workspace. No HTTP or server imports.

Combination names encode residency per stage. Stages listed before the on_demand marker load
  now. Stages listed after it stay unloaded until first use. Unlisted stages unload. A leading
  language_ picks the multilingual defaults. Every other combination uses the plain defaults.
"""

from scripts.config.launcher_profiles import (
    DEFAULT_ASR,
    DEFAULT_LLM,
    DEFAULT_MULTILINGUAL_ASR,
    DEFAULT_MULTILINGUAL_LLM,
    DEFAULT_MULTILINGUAL_TTS,
    DEFAULT_TTS,
)

STAGES = ("asr", "tts", "llm", "image", "video")

COMBINATIONS = (
    "language_llm_tts_asr",
    "llm_tts_asr",
    "llm_tts",
    "llm_tts_image",
    "llm_image",
    "llm_tts_on_demand_image",
    "llm_on_demand_tts",
    "llm_on_demand_image",
    "video",
)

_TOKENS = {"asr": "asr", "tts": "tts", "llm": "llm", "image": "image", "video": "video"}

_MULTILINGUAL_PICKS = {
    "asr": DEFAULT_MULTILINGUAL_ASR.value,
    "tts": DEFAULT_MULTILINGUAL_TTS,
    "llm": DEFAULT_MULTILINGUAL_LLM,
}
_PLAIN_PICKS = {"asr": DEFAULT_ASR.value, "tts": DEFAULT_TTS, "llm": DEFAULT_LLM}


def _stage_tokens(part):
    if not part:
        return ()
    tokens = part.split("_")
    if any(token not in _TOKENS for token in tokens):
        raise ValueError(f"Unknown combination stage in {part}")
    return tuple(_TOKENS[token] for token in tokens)


def parse_combination(name):
    """(loaded-now stages, on-demand stages, default picks) for one combination name."""
    multilingual = name.startswith("language_")
    rest = name.removeprefix("language_")
    on_part, marker, demand_part = rest.partition("_on_demand_")
    if marker and not demand_part:
        raise ValueError(f"Unknown combination {name}")
    if name.startswith("on_demand_"):
        on_part, demand_part = "", rest.removeprefix("on_demand_")
    on = _stage_tokens(on_part)
    demand = _stage_tokens(demand_part)
    if not on and not demand:
        raise ValueError(f"Unknown combination {name}")
    if set(on) & set(demand):
        raise ValueError(f"Combination {name} lists a stage twice")
    picks = _MULTILINGUAL_PICKS if multilingual else _PLAIN_PICKS
    return on, demand, dict(picks)


def combination_picks(name):
    """Default model picks for one combination, as a selection value."""
    return parse_combination(name)[2]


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
    """Load the combination's listed stages now, leave its on-demand stages for first use."""
    desired, _demand, _picks = parse_combination(name)
    desired = set(desired)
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
