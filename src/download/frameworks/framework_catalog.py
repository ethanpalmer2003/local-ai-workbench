"""Compose the llama.cpp, speech and other framework catalogs."""

from dataclasses import replace
from types import ModuleType

from src.config.shared import deactivated
from src.config.shared import inference_engines as engines
from src.config.shared.framework_taxonomy import (
    FRAMEWORKS,
    GROUPS,
    HARNESSES,
    PURPOSE_TREE,
    PURPOSES,
    TOOL_LEAVES,
    default_framework,
    service_tools,
)
from src.config.shared.framework_taxonomy import group_leaves as group_leaves
from src.config.shared.framework_taxonomy import tool_groups as tool_groups
from src.download.frameworks import update_shared
from src.download.frameworks.llamacpp import rdna_release
from src.download.frameworks.llamacpp import updates as llamacpp_updates
from src.download.frameworks.llamacpp.updates import hrx_tools as hrx_tools
from src.download.frameworks.llamacpp.updates import rdna_tools as rdna_tools
from src.download.frameworks.loom import updates as loom_updates
from src.download.frameworks.shared import other_updates
from src.download.frameworks.shared import polystrata as polystrata_updates
from src.download.frameworks.shared.other_updates import benchmark_tools as benchmark_tools
from src.download.frameworks.shared.other_updates import pi_tools as pi_tools
from src.download.frameworks.speech.asr import updates as asr_updates
from src.download.frameworks.speech.both.audiocpp import updates as audiocpp_updates
from src.download.frameworks.speech.both.audiocpp.windows import espeak as audiocpp_espeak
from src.download.frameworks.update_types import ReleaseType as ReleaseType
from src.download.frameworks.update_types import ToolSpec as ToolSpec
from src.download.frameworks.update_types import update_kind as update_kind
from src.shared.platform import api as platform_api
from src.shared.platform.selection import TARGET

CONFIG_MODULES = frozenset({__name__, update_shared.__name__, llamacpp_updates.__name__})
CATEGORIES = {**{parent: title for parent, title, _leaves in PURPOSE_TREE}, **dict(GROUPS)}
CATALOGS = {
    "llamacpp": llamacpp_updates.TOOLS,
    "speech": audiocpp_updates.TOOLS,
    "asr": asr_updates.TOOLS,
    "loom": loom_updates.TOOLS,
    "other": other_updates.TOOLS,
}
_BASE_TOOLS = [tool for tools in CATALOGS.values() for tool in tools]
LLM_TOOL_ENGINES = (
    ("llamacpp/", "llama.cpp"),
    ("koboldcpp", "KoboldCpp"),
    ("lemonade_server", "Lemonade Server"),
    ("polystrata", "PolyStrata"),
    ("avalon", "Avalon"),
    ("loom/", "Loom"),
    ("rustingstrata", "RustingStrata"),
    ("hrx/", "HRX"),
)
_LLM_RECORDS = {entry.engine: entry for entry in engines.engines(family="llm")}


def llm_engine_for_tool(tool_name: str) -> engines.Engine | None:
    """The inference engine record for one LLM catalog tool, or None for other tools."""
    for prefix, engine in LLM_TOOL_ENGINES:
        if tool_name == prefix or tool_name.startswith(prefix):
            return _LLM_RECORDS.get(engine)
    return None


def _apply_deactivated(tools: list[ToolSpec], reasons: dict[str, str]) -> list[ToolSpec]:
    """Mark central deactivated rows inactive without removing their reinstall recipe."""
    known = {tool.name for tool in tools}
    unknown = sorted(set(reasons) - known)
    if unknown:
        raise ValueError(f"Deactivated tools are not in the catalog: {', '.join(unknown)}")
    duplicated = sorted(name for name in reasons if llm_engine_for_tool(name) is not None)
    if duplicated:
        raise ValueError(
            f"LLM engine active state is owned by inference_engines.yaml, not deactivated.yaml: {', '.join(duplicated)}"
        )
    return [
        replace(tool, in_use=False, deferred_reason=reasons[tool.name]) if tool.name in reasons else tool
        for tool in tools
    ]


def _apply_inference_engines(tools: list[ToolSpec]) -> list[ToolSpec]:
    """Derive LLM catalog activity from the inference engine record's status on this target."""
    applied = []
    for tool in tools:
        record = llm_engine_for_tool(tool.name)
        if record is None or not tool.in_use or engines.is_active(record, os=TARGET):
            applied.append(tool)
            continue
        applied.append(replace(tool, in_use=False, deferred_reason=engines.inactive_reason(record, os=TARGET)))
    return applied


_DEACTIVATED_TOOLS = _apply_deactivated(_BASE_TOOLS, deactivated.records())
_BASE_IN_USE = {tool.name: tool.in_use for tool in _DEACTIVATED_TOOLS}
TOOLS = _apply_inference_engines(_DEACTIVATED_TOOLS)

update_shared.MANAGED_HANDLERS.update(
    {
        ReleaseType.NPM: other_updates.process_tool,
        ReleaseType.BAT: other_updates.process_tool,
        ReleaseType.DESKTOP: other_updates.process_tool,
        ReleaseType.PATCHES: rdna_release.process_tool,
        ReleaseType.UV_TOOL: other_updates.process_uv_tool,
    }
)
update_shared.MANAGED_HANDLERS[ReleaseType.NATIVE_BUILD] = asr_updates.process_whisper
update_shared.MANAGED_HANDLERS[ReleaseType.PYPI] = audiocpp_updates.process_pypi
update_shared.INSTALLERS["speech/both/audiocpp/additions/espeak-ng"] = audiocpp_espeak.extract_espeak
update_shared.INSTALLERS["koboldcpp"] = other_updates.install_koboldcpp
update_shared.INSTALLERS["lemonade_server"] = other_updates.install_lemonade
update_shared.INSTALLERS["coding_agent/codex"] = other_updates.install_codex
update_shared.INSTALLERS["polystrata"] = polystrata_updates.install_polystrata
update_shared.RELEASE_INSTALLERS[ReleaseType.SDK] = loom_updates.install_sdk
update_shared.SOURCE_PATCH_WRITER = llamacpp_updates.snapshot_source_patches
update_shared.SOURCE_DIRTY_CHECK = llamacpp_updates.source_dirty
update_shared.SOURCE_AHEAD_CHECK = llamacpp_updates.source_ahead
update_shared.RELEASE_NOTES["llamacpp/rocm-lemonade"] = llamacpp_updates.release_notes
update_shared.RELEASE_RESOLVERS["llamacpp/vulkan-stable"] = llamacpp_updates.stable_release
update_shared.RELEASE_RESOLVERS["polystrata"] = polystrata_updates.polystrata_release


HARNESS_TOOLS = HARNESSES


def _target_specs(target: str) -> ModuleType:
    return platform_api.target_module_for(target, "src.download.frameworks", "download_specs")


def tool_in_use(tool: ToolSpec, target: str = TARGET) -> bool:
    """Whether one catalog row is active on a target, using its engine record and download specs."""
    record = llm_engine_for_tool(tool.name)
    if record is not None:
        base = _BASE_IN_USE.get(tool.name, tool.in_use)
        return bool(base) and engines.is_active(record, os=target)
    if target == TARGET:
        return tool.in_use
    specs = _target_specs(target)
    if tool.name == "comfyui/rocm":
        return bool(specs.OTHER["comfyui_in_use"])
    if tool.name.startswith("speech/both/audiocpp/"):
        audio = specs.AUDIOCPP
        return bool(audio["additions_in_use"] if "/additions/" in tool.name else audio["in_use"])
    return tool.in_use


def default_tool_names(target: str = TARGET) -> tuple[str, ...]:
    """Active catalog tools for the default stack on this target, including ComfyUI when active."""
    frameworks = {default_framework(purpose, target) for purpose in PURPOSES} - {None}
    prefixes = [prefix for framework in FRAMEWORKS if framework.id in frameworks for prefix in framework.tools]
    prefixes.extend(
        prefix
        for leaf, _title, entries in TOOL_LEAVES
        if leaf == "chat-interfaces"
        for entry in entries
        for prefix in entry.tools
    )
    names = (
        tool.name
        for tool in TOOLS
        if tool_in_use(tool, target)
        and not tool.name.startswith("llamacpp/additions/")
        and any(tool.name == prefix or tool.name.startswith(prefix) for prefix in prefixes)
    )
    return tuple(dict.fromkeys(names))


def tool_deferred_reason(tool: ToolSpec, target: str = TARGET) -> str:
    """Why one catalog row is inactive on a target, empty when it is active."""
    if tool_in_use(tool, target):
        return ""
    record = llm_engine_for_tool(tool.name)
    if record is not None:
        reason = engines.inactive_reason(record, os=target)
        if reason:
            return reason
    if target == TARGET:
        return tool.deferred_reason or ""
    specs = _target_specs(target)
    if tool.name == "comfyui/rocm":
        return str(specs.OTHER.get("comfyui_deferred") or "")
    if tool.name == "speech/both/audiocpp/additions/espeak-ng":
        return str(specs.AUDIOCPP.get("deferred_espeak") or "")
    if tool.name == "speech/both/audiocpp/additions/mecab":
        return str(specs.AUDIOCPP.get("deferred_mecab") or "")
    return tool.deferred_reason or ""


def _active_tool_names(target: str) -> set[str]:
    return {tool.name for tool in TOOLS if tool_in_use(tool, target)}


def active_harness_ids(target: str = TARGET) -> frozenset[str]:
    """Harness ids whose framework catalog rows are active (in_use=True) on an operating system."""
    active = _active_tool_names(target)
    return frozenset(harness for harness, tool_name in HARNESS_TOOLS.items() if tool_name in active)


def _active_framework_ids(target: str = TARGET) -> frozenset[str]:
    active = _active_tool_names(target)

    def covered(prefix: str) -> bool:
        return any(name == prefix or name.startswith(prefix) for name in active)

    return frozenset(framework.id for framework in FRAMEWORKS if any(covered(tool) for tool in framework.tools))


def active_service_ids(target: str = TARGET) -> frozenset[str]:
    """Workbench service ids whose catalog rows are active (in_use=True) on an operating system."""
    active = _active_tool_names(target)

    def covered(prefix: str) -> bool:
        return any(name == prefix or name.startswith(prefix) for name in active)

    return frozenset(
        service for service, prefixes in service_tools().items() if any(covered(tool) for tool in prefixes)
    )


def framework_state(framework_id: str, purpose: str, target: str) -> str:
    """Default, active or inactive for one framework and purpose on an operating system."""
    if framework_id not in _active_framework_ids(target):
        return "inactive"
    return "default" if default_framework(purpose, target) == framework_id else "active"
