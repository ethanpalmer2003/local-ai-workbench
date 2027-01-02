"""One taxonomy for frameworks and harnesses: purposes, catalog rows, activity, defaults.

Purposes are the model categories the workbench selects frameworks for, and purpose groups are its
one grouping vocabulary: a tool with several purposes appears under each group. Each framework
lists the framework catalog tool prefixes whose in_use flag marks active. The default
framework for a purpose is declared once for both systems or per system. A null entry leaves that
purpose with no default there (Linux videogen, because ComfyUI ROCm is Windows-only). The default
ranks above an active framework, and both rank above an inactive one.
"""

from dataclasses import dataclass

from src.config.shared import default_stack

TARGETS: tuple[str, ...] = ("windows", "linux")
TARGET_TITLES: dict[str, str] = {"windows": "Windows", "linux": "Linux"}
FAMILY_TITLES: dict[str, str] = {
    "llm": "Engines: LLM inference",
    "speech": "Engines: Speech",
    "media": "Engines: Image and video",
}
FAMILY_PURPOSES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("llm", ("llm-coding", "llm-multilingual", "llm-chat", "llm-projector", "embedding")),
    ("speech", ("asr", "tts", "tts-multilingual")),
    ("media", ("image", "videogen")),
)
PURPOSE_TREE: tuple[tuple[str, str, tuple[str, ...]], ...] = tuple(
    (family, FAMILY_TITLES[family], leaves) for family, leaves in FAMILY_PURPOSES
)
PURPOSES: tuple[str, ...] = tuple(leaf for _parent, _title, leaves in PURPOSE_TREE for leaf in leaves)
STAGE_PURPOSES: dict[str, tuple[str, ...]] = {
    "asr": ("asr", "asr-multilingual"),
    "llm": ("llm-coding", "llm-multilingual", "llm-chat", "llm-projector", "embedding"),
    "image": ("image",),
    "tts": ("tts", "tts-multilingual"),
    "videogen": ("videogen",),
}
DEFAULT_STACK = "default-stack"
DEFAULT_STACK_PURPOSE = "llm-coding"
_CODING_FRAMEWORKS = {"polystrata": "polystrata", "strata": "strata", "llamacpp": "llamacpp"}


@dataclass(frozen=True)
class Framework:
    """One engine the workbench selects: its purposes and the catalog rows that show it active."""

    id: str
    purposes: tuple[str, ...]
    tools: tuple[str, ...]


@dataclass(frozen=True)
class Engine:
    """One engine or tool family in the catalog: its id, label and catalog tool prefixes."""

    id: str
    title: str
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
    Framework("polystrata", ("llm-coding", "llm-chat"), ("polystrata",)),
    Framework("strata", ("llm-coding",), ("strata/",)),
    Framework("rustingstrata", ("llm-coding",), ("rustingstrata",)),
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
    "llm-coding": "LLM: Coding",
    "llm-multilingual": "LLM: Multilingual",
    "llm-chat": "LLM: Chat",
    "llm-projector": "LLM: Projector",
    "asr": "ASR",
    "tts": "TTS",
    "tts-multilingual": "TTS: Multilingual",
    "image": "Image",
    "videogen": "Video",
    "embedding": "Embedding",
}
LLM_PURPOSES: tuple[str, ...] = PURPOSE_TREE[0][2]
EXTRA_GROUPS: tuple[tuple[str, str], ...] = (
    ("harnesses", "Harnesses"),
    ("benchmarks", "Benchmarks"),
    ("review", "Tools: Review"),
    ("tools", "Tools"),
)
TOOL_GROUP_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("speech/asr/", ("asr",)),
    ("koboldcpp", ("tools",)),
    ("lemonade_server", ("llm-chat",)),
    ("avalon", LLM_PURPOSES),
    ("loom/", LLM_PURPOSES),
    ("coding_agent/", ("harnesses",)),
    ("benchmarks/jscpd", ("review",)),
    ("benchmarks/codecharta", ("review",)),
    ("benchmarks/typescript", ("review",)),
    ("shared/pstack", ("review",)),
    ("benchmarks/", ("benchmarks",)),
    ("tools/", ("tools",)),
)
ENGINE_GROUPS: tuple[tuple[str, tuple[Engine, ...]], ...] = (
    (
        "llm",
        (
            Engine("llamacpp", "llama.cpp", ("llamacpp/",)),
            Engine("hrx", "HRX", ("hrx/",)),
            Engine("polystrata", "PolyStrata", ("polystrata",)),
            Engine("strata", "Strata", ("strata/",)),
            Engine("avalon", "Avalon", ("avalon",)),
            Engine("loom", "Loom", ("loom/",)),
            Engine("rustingstrata", "RustingStrata", ("rustingstrata",)),
            Engine("lemonade_server", "Lemonade Server", ("lemonade_server",)),
        ),
    ),
    (
        "speech",
        (
            Engine("audiocpp", "AudioCpp", ("speech/both/audiocpp/",)),
            Engine("parakeetcpp", "parakeet.cpp", ("speech/asr/parakeetcpp/",)),
            Engine("whispercpp", "whisper.cpp", ("speech/asr/whispercpp/",)),
            Engine("nemo-speechcpp", "NeMo-Speech.cpp", ("speech/asr/nemo-speechcpp/",)),
            Engine("speechcpp", "speech.cpp", ("speech/asr/speechcpp/",)),
            Engine("funasr", "FunASR", ("speech/asr/funasr/",)),
        ),
    ),
    ("media", (Engine("sdcpp", "sd.cpp", ("sdcpp/",)), Engine("comfyui", "ComfyUI", ("comfyui/",)))),
)
TOOL_LEAVES: tuple[tuple[str, str, tuple[Engine, ...]], ...] = (
    (
        "chat-interfaces",
        "Interfaces: Chat",
        (Engine("koboldcpp", "KoboldCpp", ("koboldcpp",)), Engine("openwebui", "Open WebUI", ("tools/open-webui",))),
    ),
    (
        "coding-tools",
        "Tools: Coding",
        (
            Engine("codebase-memory-mcp", "codebase-memory-mcp", ("tools/codebase-memory-mcp",)),
            Engine("graphifyy", "Graphifyy", ("tools/graphifyy",)),
        ),
    ),
    (
        "benchmarks",
        "Benchmarks",
        (
            Engine("aider-polyglot", "Aider polyglot", ("benchmarks/aider-polyglot",)),
            Engine("club-rdna16", "Club RDNA16", ("benchmarks/club-rdna16",)),
            Engine("speed-bench", "Speed bench", ("benchmarks/speed-bench",)),
        ),
    ),
    (
        "review-tools",
        "Tools: Review",
        (
            Engine("jscpd", "jscpd", ("benchmarks/jscpd",)),
            Engine("codecharta", "CodeCharta", ("benchmarks/codecharta",)),
            Engine("typescript", "TypeScript", ("benchmarks/typescript",)),
            Engine("pstack", "pstack", ("shared/pstack",)),
        ),
    ),
)
TOOL_LEAF_TITLES: dict[str, str] = {leaf: title for leaf, title, _entries in TOOL_LEAVES}
GROUPS: tuple[tuple[str, str], ...] = tuple((purpose, PURPOSE_TITLES[purpose]) for purpose in PURPOSES) + EXTRA_GROUPS


def coding_default() -> str:
    """The coding framework named by the default stack backend."""
    backend = default_stack.load().backend
    key = backend.replace(".", "").replace(" ", "").lower()
    try:
        return _CODING_FRAMEWORKS[key]
    except KeyError as error:
        raise ValueError(f"Default stack backend has no framework id: {backend!r}") from error


def service_tools() -> dict[str, tuple[str, ...]]:
    """Catalog prefixes of every workbench service: purpose frameworks and chat interfaces."""
    services = {framework.id: framework.tools for framework in FRAMEWORKS}
    for leaf, _title, entries in TOOL_LEAVES:
        if leaf == "chat-interfaces":
            services.update({entry.id: entry.tools for entry in entries})
    return services


def stage_for_category(category: str) -> str | None:
    """The backend stage family for one model category."""
    for stage, categories in STAGE_PURPOSES.items():
        if category in categories:
            return stage
    return None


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


def _matches(tool_name: str, prefixes: tuple[str, ...]) -> bool:
    return any(tool_name == prefix or tool_name.startswith(prefix) for prefix in prefixes)


def component_owner(tool_name: str) -> tuple[str, str, str]:
    """The section, leaf and entry owning one catalog tool: frameworks, tools or harnesses."""
    for leaf, entries in ENGINE_GROUPS:
        for entry in entries:
            if _matches(tool_name, entry.tools):
                return ("frameworks", leaf, entry.id)
    for leaf, _title, entries in TOOL_LEAVES:
        for entry in entries:
            if _matches(tool_name, entry.tools):
                return ("tools", leaf, entry.id)
    for harness, prefix in HARNESSES.items():
        if _matches(tool_name, (prefix,)):
            return ("harnesses", "harnesses", harness)
    raise ValueError(f"No taxonomy component owns catalog tool: {tool_name}")


def default_framework(purpose: str, target: str) -> str | None:
    """The default framework for one purpose on this OS. None when that purpose has none there."""
    entry = DEFAULTS[purpose]
    choice = entry[target] if target in entry else entry.get("both")
    if not choice:
        return None
    return coding_default() if choice == DEFAULT_STACK and purpose == DEFAULT_STACK_PURPOSE else choice


def _validate_stages() -> None:
    covered = {category for categories in STAGE_PURPOSES.values() for category in categories}
    missing = set(PURPOSES) - covered
    if missing:
        raise ValueError(f"Framework taxonomy purposes without a stage family: {sorted(missing)}")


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


def _validate_targets() -> None:
    if set(TARGET_TITLES) != set(TARGETS):
        raise ValueError("Framework taxonomy target titles must cover TARGETS")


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


def _validate_entries(leaf: str, entries: tuple[Engine, ...]) -> None:
    ids = [entry.id for entry in entries]
    if len(set(ids)) != len(ids):
        raise ValueError(f"Framework taxonomy component leaf {leaf} repeats an entry")
    if not entries:
        raise ValueError(f"Framework taxonomy component leaf {leaf} needs entries")
    for entry in entries:
        if not entry.title.strip():
            raise ValueError(f"Framework taxonomy component {entry.id} needs a title")
        if not entry.tools and leaf != "llm":
            raise ValueError(f"Framework taxonomy component {entry.id} needs catalog tools")


def _validate_components() -> None:
    engine_ids = [leaf for leaf, _entries in ENGINE_GROUPS]
    if engine_ids != [family for family, _leaves in FAMILY_PURPOSES]:
        raise ValueError("Framework taxonomy engine groups must mirror the purpose families")
    titles = [title.casefold() for title in FAMILY_TITLES.values()]
    if len(set(titles)) != len(titles):
        raise ValueError("Framework taxonomy families repeat a title")
    tool_ids = [leaf for leaf, _title, _entries in TOOL_LEAVES]
    leaf_ids = engine_ids + tool_ids
    if len(set(leaf_ids)) != len(leaf_ids):
        raise ValueError("Framework taxonomy component leaves repeat")
    for leaf, entries in ENGINE_GROUPS:
        _validate_entries(leaf, entries)
    for leaf, title, entries in TOOL_LEAVES:
        if not title.strip():
            raise ValueError(f"Framework taxonomy component leaf {leaf} needs a title")
        _validate_entries(leaf, entries)


def _validate() -> None:
    _validate_purposes()
    _validate_stages()
    _validate_tree()
    _validate_targets()
    _validate_frameworks()
    _validate_defaults()
    _validate_groups()
    _validate_components()


_validate()
