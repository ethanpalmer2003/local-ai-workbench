"""Shared stage load/unload rules for the speech workspace. No HTTP or server imports.

Combination names list Load on first stages unmarked, then Evictable or Preload stages after
  the matching evictable or preload label. Unlisted stages are Unloaded. No combination uses
  Preload unless it says preload. A leading language- picks the multilingual defaults. Every
  other combination uses the plain defaults.
"""

from scripts.config.launcher_profiles import (
    DEFAULT_ASR,
    DEFAULT_LLM,
    DEFAULT_MULTILINGUAL_LLM,
    DEFAULT_MULTILINGUAL_TTS,
    DEFAULT_TTS,
)
from scripts.launchers.shared.services.service_lifecycle import MODES, PRIORITY_VALUES, STAGES

COMBINATIONS = (
    "language-llm-tts-asr",
    "llm-tts-asr",
    "llm-tts",
    "llm-tts-image",
    "llm-image",
    "llm-tts-evictable-image",
    "llm-evictable-tts",
    "llm-evictable-image",
    "videogen",
)

_TOKENS = {stage: stage for stage in STAGES}

_MULTILINGUAL_PICKS = {"asr": DEFAULT_ASR.value, "tts": DEFAULT_MULTILINGUAL_TTS, "llm": DEFAULT_MULTILINGUAL_LLM}
_PLAIN_PICKS = {"asr": DEFAULT_ASR.value, "tts": DEFAULT_TTS, "llm": DEFAULT_LLM}


def _parse_combination(name):
    """(stage modes, default picks) for one combination name."""
    multilingual = name.startswith("language-")
    rest = name.removeprefix("language-")
    if not rest or rest.startswith("-") or rest.endswith("-") or "--" in rest:
        raise ValueError(f"Unknown combination {name}")
    mode = "load-on-first"
    seen_labels = set()
    marker_pending = False
    residency = {}
    for token in rest.split("-"):
        if token in ("evictable", "preload"):
            if token in seen_labels or marker_pending:
                raise ValueError(f"Unknown combination {name}")
            seen_labels.add(token)
            mode = token
            marker_pending = True
        elif token in _TOKENS:
            stage = _TOKENS[token]
            if stage in residency:
                raise ValueError(f"Combination {name} lists a stage twice")
            residency[stage] = mode
            marker_pending = False
        else:
            raise ValueError(f"Unknown combination stage in {token}")
    if not residency or marker_pending:
        raise ValueError(f"Unknown combination {name}")
    picks = _MULTILINGUAL_PICKS if multilingual else _PLAIN_PICKS
    return residency, dict(picks)


def combination_picks(name):
    """Default model picks for one combination, as a selection value."""
    return _parse_combination(name)[1]


def plain_picks():
    """Plain workbench model picks."""
    return dict(_PLAIN_PICKS)


def multilingual_picks():
    """Language practice model picks."""
    return dict(_MULTILINGUAL_PICKS)


def reset_default(runtime, sessions):
    """Reset to plain picks with every available stage on load-on-first, then answer the catalog."""
    runtime.select(plain_picks(), lambda: sessions.reset(runtime.controls.engine))
    lifecycle = getattr(runtime, "lifecycle", None)
    release = getattr(lifecycle, "release", None)
    for selected in _available(runtime, STAGES):
        _set_mode(runtime, selected, "load-on-first")
        if callable(release):
            release(selected)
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
            "Choose an ASR, TTS, LLM, image or videogen stage and preload, load-on-first, "
            "per-request, evictable or unloaded mode"
        )
    stages = STAGES if stage == "all" else (stage,)
    stages = _available(runtime, stages)
    releasing = mode != "preload"
    if releasing and stage in ("asr", "all"):
        sessions.reset(runtime.controls.engine)
    for selected in stages:
        _set_mode(runtime, selected, mode)
        if mode == "preload":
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
        raise ValueError("Choose an ASR, TTS, LLM, image or videogen stage")
    if isinstance(priority, bool) or priority not in PRIORITY_VALUES:
        raise ValueError("Priority must be from 1 to 5")
    runtime.lifecycle.set_priority(stage, priority)
    return runtime.snapshot()


def change_priority_order(runtime, order):
    """Set eviction order from evicted first to kept longest, then answer the lifecycle snapshot."""
    if not isinstance(order, list) or any(not isinstance(stage, str) for stage in order):
        raise ValueError("Order must list speech stages")
    available = _available(runtime, STAGES)
    if len(order) != len(available) or set(order) != set(available):
        raise ValueError("Order must list every available speech stage once")
    for priority, stage in enumerate(order, start=1):
        runtime.lifecycle.set_priority(stage, priority)
    return runtime.snapshot()


def apply_combination(runtime, name, sessions):
    """Apply the combination's stage modes, preload its labeled stages and release the rest."""
    residency, _picks = _parse_combination(name)
    available = set(_available(runtime, STAGES))
    preload = [stage for stage in STAGES if stage in available and residency.get(stage) == "preload"]
    unload = [stage for stage in STAGES if stage in available and stage not in preload]
    if "asr" in unload:
        sessions.reset(runtime.controls.engine)
    for stage in STAGES:
        if stage not in available:
            continue
        _set_mode(runtime, stage, residency.get(stage, "unloaded"))
    for stage in unload:
        runtime.lifecycle.release(stage)
    for stage in preload:
        runtime.load(stage)
    return runtime.snapshot()
