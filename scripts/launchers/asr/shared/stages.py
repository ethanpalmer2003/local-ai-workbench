"""Shared stage load/unload rules for the speech workspace. No HTTP or server imports."""

STAGES = ("asr", "tts", "llm", "image", "comfyui")

# Stage-only presets: which stages stay resident. They never choose models. Model picks live in
#   the selection defaults and saved runtime selection.
COMBINATIONS = {
    "llm_tts_asr": ("asr", "tts", "llm"),
    "llm_tts": ("tts", "llm"),
    "llm_tts_image": ("tts", "llm", "image"),
    "llm_image": ("llm", "image"),
}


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
