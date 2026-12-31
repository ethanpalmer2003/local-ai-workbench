"""One taxonomy for frameworks and harnesses: purposes, catalog rows, activity and defaults.

Purposes are the model categories the workbench selects frameworks for, and the purpose groups are
the taxonomy's one grouping vocabulary: a catalog tool with several purposes appears under each
group. Each framework lists the framework catalog tool prefixes whose in_use flag says whether it is
active on an operating system.
The default framework for a purpose is declared once for both systems or per system where they
differ; a null entry leaves that purpose with no default there (Linux videogen, because ComfyUI
ROCm is Windows-only). The default ranks above an active framework, and both rank above an
inactive one.
"""

from dataclasses import dataclass

from scripts.config.shared import default_stack

TARGETS: tuple[str, ...] = ("windows", "linux")
PURPOSE_TREE: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("llm", "LLM", ("llm-coding", "llm-multilingual", "llm-chat", "llm-projector", "embedding")),
    ("speech", "Speech", ("asr", "tts", "tts-multilingual")),
    ("media", "Media", ("image", "videogen")),
)
PURPOSES: tuple[str, ...] = tuple(leaf for _parent, _title, leaves in PURPOSE_TREE for leaf in leaves)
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
KNOWN_INACTIVE_DEFAULTS: dict[str, dict[str, str]] = {}
PURPOSE_TITLES: dict[str, str] = {
    "llm-coding": "Coding LLM",
    "llm-multilingual": "Multilingual LLM",
    "llm-chat": "Chat LLM",
    "llm-projector": "LLM projector",
    "asr": "ASR",
    "tts": "TTS",
    "tts-multilingual": "Multilingual TTS",
    "image": "Image",
    "videogen": "Video",
    "embedding": "Embedding",
}
LLM_PURPOSES: tuple[str, ...] = PURPOSE_TREE[0][2]
EXTRA_GROUPS: tuple[tuple[str, str], ...] = (
    ("harnesses", "Harnesses"),
    ("benchmarks", "Benchmarks"),
    ("review", "Review tools"),
    ("tools", "Tools"),
)
TOOL_GROUP_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("speech/asr/", ("asr",)),
    ("avalon", LLM_PURPOSES),
    ("loom/", LLM_PURPOSES),
    ("rustingstrata", LLM_PURPOSES),
    ("coding_agent/", ("harnesses",)),
    ("benchmarks/jscpd", ("review",)),
    ("benchmarks/codecharta", ("review",)),
    ("benchmarks/typescript", ("review",)),
    ("shared/pstack", ("review",)),
    ("benchmarks/", ("benchmarks",)),
    ("tools/", ("tools",)),
)
GROUPS: tuple[tuple[str, str], ...] = tuple((purpose, PURPOSE_TITLES[purpose]) for purpose in PURPOSES) + EXTRA_GROUPS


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


def tool_groups(tool_name: str) -> tuple[str, ...]:
    """Every purpose group a catalog tool belongs to. A multi-purpose framework joins each purpose."""
    for framework in FRAMEWORKS:
        if any(tool_name == prefix or tool_name.startswith(prefix) for prefix in framework.tools):
            return framework.purposes
    for prefix, groups in TOOL_GROUP_RULES:
        if tool_name == prefix or tool_name.startswith(prefix):
            return groups
    raise ValueError(f"No purpose group for catalog tool: {tool_name}")


def group_leaves(group_id: str) -> tuple[str, ...]:
    """The leaf purposes one group selects: a parent selects its children, any other group itself."""
    for parent, _title, leaves in PURPOSE_TREE:
        if group_id == parent:
            return leaves
    if group_id in {group for group, _title in GROUPS}:
        return (group_id,)
    raise ValueError(f"Unknown purpose group: {group_id}")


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


def _validate_tree() -> None:
    parents = [parent for parent, _title, _leaves in PURPOSE_TREE]
    if len(set(parents)) != len(parents):
        raise ValueError("Framework taxonomy purpose parents repeat")
    if not all(title.strip() for _parent, title, _leaves in PURPOSE_TREE):
        raise ValueError("Framework taxonomy purpose parents need titles")
    tree_leaves = [leaf for _parent, _title, leaves in PURPOSE_TREE for leaf in leaves]
    if tuple(tree_leaves) != PURPOSES:
        raise ValueError("Framework taxonomy purposes must be the purpose tree leaves")
    if any(leaf not in PURPOSE_TITLES for leaf in PURPOSES):
        raise ValueError("Framework taxonomy purposes need titles")
    for _parent, parent_title, leaves in PURPOSE_TREE:
        for leaf in leaves:
            if PURPOSE_TITLES[leaf].casefold() == parent_title.casefold():
                raise ValueError(f"Framework taxonomy leaf {leaf} repeats its parent title {parent_title!r}")


def _validate_groups() -> None:
    group_ids = [group for group, _title in GROUPS]
    if len(set(group_ids)) != len(group_ids):
        raise ValueError("Framework taxonomy groups repeat")
    if set(group_ids) != set(PURPOSES) | {group for group, _title in EXTRA_GROUPS}:
        raise ValueError("Framework taxonomy groups must be the purposes plus the extra groups")
    if not all(title.strip() for _group, title in GROUPS):
        raise ValueError("Framework taxonomy groups need titles")
    for prefix, groups in TOOL_GROUP_RULES:
        unknown = set(groups) - set(group_ids)
        if unknown:
            raise ValueError(f"{prefix} names unknown groups: {sorted(unknown)}")


def _validate() -> None:
    _validate_purposes()
    _validate_tree()
    _validate_frameworks()
    _validate_defaults()
    _validate_groups()


_validate()
