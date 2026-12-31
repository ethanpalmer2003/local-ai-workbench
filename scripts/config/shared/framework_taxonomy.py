"""One taxonomy for frameworks and harnesses: purposes, catalog rows, activity and defaults.

Purposes are the model categories the workbench selects frameworks for. Each framework lists the
framework catalog tool prefixes whose in_use flag says whether it is active on an operating system.
The default framework for a purpose is declared once for both systems or per system where they
differ; a null entry leaves that purpose with no default there (Linux videogen, because ComfyUI
ROCm is Windows-only). The default ranks above an active framework, and both rank above an
inactive one.
"""

from dataclasses import dataclass

from scripts.config.shared import default_stack

TARGETS: tuple[str, ...] = ("windows", "linux")
PURPOSES: tuple[str, ...] = (
    "llm-coding",
    "llm-multilingual",
    "llm-chat",
    "llm-projector",
    "asr",
    "tts",
    "tts-multilingual",
    "image",
    "videogen",
    "embedding",
)
DEFAULT_STACK = "default-stack"
DEFAULT_STACK_PURPOSE = "llm-coding"
_CODING_FRAMEWORKS = {"polystrata": "polystrata", "strata": "strata", "llamacpp": "llamacpp"}


@dataclass(frozen=True)
class Framework:
    """One engine the workbench selects: its purposes and the catalog rows that show it active."""

    id: str
    purposes: tuple[str, ...]
    tools: tuple[str, ...]


FRAMEWORKS: tuple[Framework, ...] = (
    Framework(
        "llamacpp",
        ("llm-coding", "llm-multilingual", "llm-chat", "llm-projector", "embedding", "asr", "tts"),
        ("llamacpp/", "hrx/"),
    ),
    Framework("audiocpp", ("asr", "tts", "tts-multilingual"), ("speech/both/audiocpp/",)),
    Framework("comfyui", ("videogen", "image"), ("comfyui/",)),
    Framework("sdcpp", ("image", "videogen"), ("sdcpp/",)),
    Framework("koboldcpp", ("llm-chat", "llm-multilingual", "llm-coding"), ("koboldcpp",)),
    Framework("polystrata", ("llm-coding", "llm-chat"), ("polystrata",)),
    Framework("strata", ("llm-coding",), ("strata/",)),
    Framework("openwebui", ("llm-chat",), ("tools/open-webui",)),
)
HARNESSES: dict[str, str] = {
    "freehand": "coding_agent/freehand",
    "pi": "coding_agent/pi",
    "oppi": "coding_agent/oppi",
    "codex": "coding_agent/codex",
}
DEFAULTS: dict[str, dict[str, str | None]] = {
    "llm-coding": {"both": DEFAULT_STACK},
    "llm-multilingual": {"both": "llamacpp"},
    "llm-chat": {"both": "llamacpp"},
    "llm-projector": {"both": "llamacpp"},
    "embedding": {"both": "llamacpp"},
    "asr": {"both": "audiocpp"},
    "tts": {"both": "audiocpp"},
    "tts-multilingual": {"both": "audiocpp"},
    "image": {"both": "sdcpp"},
    "videogen": {"windows": "comfyui", "linux": None},
}
KNOWN_INACTIVE_DEFAULTS: dict[str, dict[str, str]] = {
    "linux": {"audiocpp": "AudioCpp publishes Windows release assets only"}
}


def coding_default() -> str:
    """The coding framework named by the default stack backend."""
    backend = default_stack.load().backend
    key = backend.replace(".", "").replace(" ", "").lower()
    try:
        return _CODING_FRAMEWORKS[key]
    except KeyError as error:
        raise ValueError(f"Default stack backend has no framework id: {backend!r}") from error


def purposes_of(framework_id: str) -> tuple[str, ...]:
    """The purposes one framework serves."""
    for framework in FRAMEWORKS:
        if framework.id == framework_id:
            return framework.purposes
    raise ValueError(f"Unknown framework: {framework_id}")


def default_framework(purpose: str, target: str) -> str | None:
    """The default framework for one purpose on this OS; None when that purpose has none there."""
    entry = DEFAULTS[purpose]
    choice = entry[target] if target in entry else entry.get("both")
    if not choice:
        return None
    return coding_default() if choice == DEFAULT_STACK and purpose == DEFAULT_STACK_PURPOSE else choice


def _validate_purposes() -> None:
    if len(set(PURPOSES)) != len(PURPOSES):
        raise ValueError("Framework taxonomy purposes repeat")
    if set(DEFAULTS) != set(PURPOSES):
        raise ValueError("Framework defaults must cover exactly the purposes")


def _validate_frameworks() -> None:
    ids = {framework.id for framework in FRAMEWORKS}
    if len(ids) != len(FRAMEWORKS):
        raise ValueError("Framework taxonomy ids repeat")
    for framework in FRAMEWORKS:
        unknown = set(framework.purposes) - set(PURPOSES)
        if unknown:
            raise ValueError(f"{framework.id} names unknown purposes: {sorted(unknown)}")
        if not framework.purposes or not framework.tools:
            raise ValueError(f"{framework.id} needs purposes and catalog tools")


def _validate_defaults() -> None:
    ids = {framework.id for framework in FRAMEWORKS}
    for purpose in DEFAULTS:
        entry = DEFAULTS[purpose]
        if not ({"both"} & set(entry) or set(TARGETS) <= set(entry)):
            raise ValueError(f"{purpose} default must name both targets or each one")
        for target in TARGETS:
            framework_id = default_framework(purpose, target)
            if framework_id is None:
                continue
            if framework_id not in ids:
                raise ValueError(f"{purpose} default {framework_id} is not a framework")
            if purpose not in purposes_of(framework_id):
                raise ValueError(f"{purpose} default {framework_id} does not serve it")


def _validate() -> None:
    _validate_purposes()
    _validate_frameworks()
    _validate_defaults()


_validate()
