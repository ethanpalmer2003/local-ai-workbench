"""Compose the llama.cpp, speech and other framework catalogs."""

from scripts.config.shared.framework_taxonomy import FRAMEWORKS, GROUPS, HARNESSES, PURPOSE_TREE, default_framework
from scripts.config.shared.framework_taxonomy import group_leaves as group_leaves
from scripts.config.shared.framework_taxonomy import tool_groups as tool_groups
from scripts.download.frameworks import update_shared
from scripts.download.frameworks.llamacpp import rdna_release
from scripts.download.frameworks.llamacpp import updates as llamacpp_updates
from scripts.download.frameworks.llamacpp.updates import hrx_tools as hrx_tools
from scripts.download.frameworks.llamacpp.updates import rdna_tools as rdna_tools
from scripts.download.frameworks.loom import updates as loom_updates
from scripts.download.frameworks.shared import other_updates
from scripts.download.frameworks.shared.other_updates import benchmark_tools as benchmark_tools
from scripts.download.frameworks.shared.other_updates import pi_tools as pi_tools
from scripts.download.frameworks.speech.asr import updates as asr_updates
from scripts.download.frameworks.speech.both.audiocpp import updates as audiocpp_updates
from scripts.download.frameworks.speech.both.audiocpp.windows import espeak as audiocpp_espeak
from scripts.download.frameworks.update_types import ReleaseType as ReleaseType
from scripts.download.frameworks.update_types import ToolSpec as ToolSpec
from scripts.download.frameworks.update_types import update_kind as update_kind

CONFIG_MODULES = frozenset({__name__, update_shared.__name__, llamacpp_updates.__name__})
CATEGORIES = {**{parent: title for parent, title, _leaves in PURPOSE_TREE}, **dict(GROUPS)}
CATALOGS = {
    "llamacpp": llamacpp_updates.TOOLS,
    "speech": audiocpp_updates.TOOLS,
    "asr": asr_updates.TOOLS,
    "loom": loom_updates.TOOLS,
    "other": other_updates.TOOLS,
}
TOOLS = [tool for tools in CATALOGS.values() for tool in tools]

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
update_shared.INSTALLERS["coding_agent/codex"] = other_updates.install_codex
update_shared.RELEASE_INSTALLERS[ReleaseType.SDK] = loom_updates.install_sdk
update_shared.SOURCE_PATCH_WRITER = llamacpp_updates.snapshot_source_patches
update_shared.SOURCE_DIRTY_CHECK = llamacpp_updates.source_dirty
update_shared.SOURCE_AHEAD_CHECK = llamacpp_updates.source_ahead
update_shared.RELEASE_NOTES["llamacpp/rocm-lemonade"] = llamacpp_updates.release_notes
update_shared.RELEASE_RESOLVERS["llamacpp/vulkan-stable"] = llamacpp_updates.stable_release


HARNESS_TOOLS = HARNESSES


def active_harness_ids() -> frozenset[str]:
    """Harness ids whose framework catalog rows are active (in_use=True)."""
    active = {tool.name for tool in TOOLS if tool.in_use}
    return frozenset(harness for harness, tool_name in HARNESS_TOOLS.items() if tool_name in active)


def _active_framework_ids() -> frozenset[str]:
    active = {tool.name for tool in TOOLS if tool.in_use}

    def covered(prefix: str) -> bool:
        return any(name == prefix or name.startswith(prefix) for name in active)

    return frozenset(framework.id for framework in FRAMEWORKS if any(covered(tool) for tool in framework.tools))


def active_service_ids() -> frozenset[str]:
    """Workbench service ids whose framework rows are active (in_use=True) on this OS."""
    return _active_framework_ids()


def framework_state(framework_id: str, purpose: str, target: str) -> str:
    """Default, active or inactive for one framework and purpose on an operating system."""
    if framework_id not in _active_framework_ids():
        return "inactive"
    return "default" if default_framework(purpose, target) == framework_id else "active"
