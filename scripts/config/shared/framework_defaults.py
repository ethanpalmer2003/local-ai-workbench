"""Default framework for each model category.

One owner for the category defaults the workbench reads. The coding default follows the default
stack's backend rather than repeating that pick, so moving `default_stack.yaml` moves the
workbench's default coding service with it.
"""

from scripts.config.models.catalog import CATEGORIES
from scripts.config.shared import default_stack

_CODING_FRAMEWORKS = {"polystrata": "polystrata", "strata": "strata", "llamacpp": "llamacpp"}


def _coding_default() -> str:
    backend = default_stack.load().backend
    key = backend.replace(".", "").replace(" ", "").lower()
    try:
        return _CODING_FRAMEWORKS[key]
    except KeyError as error:
        raise ValueError(f"Default stack backend has no framework id: {backend!r}") from error


DEFAULT_FRAMEWORKS: dict[str, str] = {
    "llm-coding": _coding_default(),
    "llm-multilingual": "llamacpp",
    "llm-chat": "llamacpp",
    "llm-projector": "llamacpp",
    "asr": "audiocpp",
    "tts": "audiocpp",
    "tts-multilingual": "audiocpp",
    "image": "sdcpp",
    "videogen": "comfyui",
    "embedding": "llamacpp",
}

if set(DEFAULT_FRAMEWORKS) != set(CATEGORIES):
    raise ValueError("DEFAULT_FRAMEWORKS must cover exactly the model catalog categories")
