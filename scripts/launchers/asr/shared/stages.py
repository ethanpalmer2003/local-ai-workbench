"""Shared stage load/unload rules for the speech workspace. No HTTP or server imports."""


def change(runtime, body, sessions):
    """Apply one load/unload action to a stage or all stages, then answer the lifecycle snapshot."""
    stage, action = body.get("stage"), body.get("action")
    if stage not in ("asr", "tts", "llm", "image", "all") or action not in ("load", "unload"):
        raise ValueError("Choose an ASR, TTS, LLM or image stage and load/unload action")
    stages = ("asr", "tts", "llm", "image") if stage == "all" else (stage,)
    groups = getattr(runtime.lifecycle, "groups", None)
    if isinstance(groups, dict):
        stages = tuple(selected for selected in stages if selected in groups)
    if action == "unload" and stage in ("asr", "all"):
        sessions.reset(runtime.controls.engine)
    for selected in stages:
        if action == "load":
            runtime.load(selected)
        else:
            runtime.lifecycle.release(selected)
    return runtime.snapshot()
