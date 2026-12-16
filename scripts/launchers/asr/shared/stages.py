"""Shared stage load/unload rules for the speech workspace. No HTTP or server imports.

Combination names encode residency per stage. Stages listed before the on_demand marker load
  now. Stages listed after it stay unloaded until first use. Unlisted stages unload. A leading
  language_ picks the multilingual defaults. Every other combination uses the plain defaults.
"""

from scripts.config.launcher_profiles import (
    DEFAULT_ASR,
    DEFAULT_LLM,
    DEFAULT_MULTILINGUAL_LLM,
    DEFAULT_MULTILINGUAL_TTS,
    DEFAULT_TTS,
)
from scripts.launchers.shared.services.service_lifecycle import MODES, PRIORITY_VALUES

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

_MULTILINGUAL_PICKS = {"asr": DEFAULT_ASR.value, "tts": DEFAULT_MULTILINGUAL_TTS, "llm": DEFAULT_MULTILINGUAL_LLM}
_PLAIN_PICKS = {"asr": DEFAULT_ASR.value, "tts": DEFAULT_TTS, "llm": DEFAULT_LLM}


def _stage_tokens(part):
    if not part:
        return ()
    tokens = part.split("_")
    if any(token not in _TOKENS for token in tokens):
        raise ValueError(f"Unknown combination stage in {part}")
    return tuple(_TOKENS[token] for token in tokens)


def _parse_combination(name):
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
    return _parse_combination(name)[2]


def _default_picks():
    """Plain workbench model pick values."""
    return dict(_PLAIN_PICKS)


def reset_default(runtime, sessions):
    """Reset picks to plain workbench defaults, then answer the model catalog."""
    runtime.select(_default_picks(), lambda: sessions.reset(runtime.controls.engine))
    return runtime.controls.catalog()


def select_combination(runtime, name, sessions):
    """Select one combination's model picks without changing modes or loading any stage."""
    picks = combination_picks(name)
    runtime.select(picks, lambda: sessions.reset(runtime.controls.engine))
    return runtime.snapshot()


def _available(runtime, stages):
    groups = getattr(runtime.lifecycle, "groups", None)
    if isinstance(groups, dict):
        return tuple(selected for selected in stages if selected in groups)
    return stages


def _set_mode(runtime, stage, mode):
    modes = getattr(getattr(runtime, "lifecycle", None), "modes", None)
    if isinstance(modes, dict):
        modes[stage] = mode


def change(runtime, body, sessions):
    """Apply one stage mode, then answer the lifecycle snapshot."""
    stage, mode = body.get("stage"), body.get("mode")
    if stage not in (*STAGES, "all") or mode not in MODES:
        raise ValueError(
            "Choose an ASR, TTS, LLM, image or video stage and loaded, on_demand, "
            "per_request, evictable or unloaded mode"
        )
    stages = STAGES if stage == "all" else (stage,)
    stages = _available(runtime, stages)
    releasing = mode != "loaded"
    if releasing and stage in ("asr", "all"):
        sessions.reset(runtime.controls.engine)
    for selected in stages:
        _set_mode(runtime, selected, mode)
        if mode == "loaded":
            runtime.load(selected)
        else:
            states = getattr(getattr(runtime, "lifecycle", None), "states", None)
            state = states.get(selected) if isinstance(states, dict) else None
            if state != "external":
                runtime.lifecycle.release(selected)
    return runtime.snapshot()


def change_priority(runtime, body):
    """Set one stage's eviction priority, then answer the lifecycle snapshot."""
    stage, priority = body.get("stage"), body.get("priority")
    if stage not in STAGES or not _available(runtime, (stage,)):
        raise ValueError("Choose an ASR, TTS, LLM, image or video stage")
    if isinstance(priority, bool) or priority not in PRIORITY_VALUES:
        raise ValueError("Priority must be from 1 to 5")
    runtime.lifecycle.set_priority(stage, priority)
    return runtime.snapshot()


def apply_combination(runtime, name, sessions):
    """Load the combination's listed stages now, leave its on-demand stages for first use."""
    desired, demand, _picks = _parse_combination(name)
    desired = set(desired)
    demand = set(demand)
    available = set(_available(runtime, STAGES))
    unload = [stage for stage in STAGES if stage in available and stage not in desired]
    if "asr" in unload:
        sessions.reset(runtime.controls.engine)
    for stage in STAGES:
        if stage not in available:
            continue
        selected_mode = "loaded" if stage in desired else "on_demand" if stage in demand else "unloaded"
        _set_mode(runtime, stage, selected_mode)
    for stage in unload:
        runtime.lifecycle.release(stage)
    for stage in STAGES:
        if stage in desired and stage in available:
            runtime.load(stage)
    return runtime.snapshot()
