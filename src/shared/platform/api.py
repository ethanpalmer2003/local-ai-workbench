"""The OS-neutral facade over the Windows and Linux platform packages."""

import importlib
from collections.abc import Callable, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

from src.shared.platform.environment import SYSTEM_ENV_KEYS
from src.shared.platform.gpu_memory_types import GpuAdapterCounter, GpuMemorySnapshot, GpuProcessUsage
from src.shared.platform.selection import (
    IS_WINDOWS,
    SUPPORTED_TARGETS,
    TARGET,
    UnsupportedPlatformError,
    current_target,
    python_platform,
)
from src.shared.platform.windows import paths as windows_paths

if IS_WINDOWS:
    from src.shared.platform.windows import autostart as _autostart
    from src.shared.platform.windows import desktop as _desktop
    from src.shared.platform.windows import execution as _execution
    from src.shared.platform.windows import launch as _launch
    from src.shared.platform.windows import paths as _paths
    from src.shared.platform.windows import processes as _processes
else:
    from src.shared.platform.linux import autostart as _autostart
    from src.shared.platform.linux import desktop as _desktop
    from src.shared.platform.linux import execution as _execution
    from src.shared.platform.linux import launch as _launch
    from src.shared.platform.linux import paths as _paths
    from src.shared.platform.linux import processes as _processes

EXECUTABLE_SUFFIX = _paths.EXE_SUFFIX
VENV_DIRECTORY_NAME = _paths.VENV_BIN_NAME
HSA_LIBRARY_NAME = _paths.HSA_RUNTIME_NAME


def target_module(prefix: str, name: str) -> ModuleType:
    """Import `name` from the selected target package under `prefix`."""
    return importlib.import_module(f"{prefix}.{TARGET}.{name}")


def target_module_for(target: str, prefix: str, name: str) -> ModuleType:
    """Import `name` from a named supported target package under `prefix`."""
    if target not in SUPPORTED_TARGETS:
        raise UnsupportedPlatformError(f"Unsupported target {target!r}")
    return importlib.import_module(f"{prefix}.{target}.{name}")


def ubuntu_release_version() -> str | None:
    """The Ubuntu release this host follows, or None outside an Ubuntu family Linux host."""
    return _paths.ubuntu_release_version()


def hrx_runtime_environment(runtime_dir: Path, existing: Mapping[str, str | None] | None = None) -> dict[str, str]:
    """Extra environment variables the HRX runtime needs on this target."""
    return _paths.hrx_runtime_environment(runtime_dir, existing)


def ensure_directory_link(alias: Path, target: Path) -> None:
    """Expose one directory through the target's link primitive."""
    return _paths.ensure_directory_link(alias, target)


def codex_cli(env: Mapping[str, str] | None = None) -> Path | None:
    """Locate the Codex CLI executable on this target."""
    return _paths.codex_cli(env)


def windows_tool_paths() -> windows_paths.WindowsToolPaths:
    """Return the native build tool bindings for the Windows target."""
    return windows_paths.tool_paths()


def rocm_dist_dir(platform_dir: Path) -> Path:
    """The AMD ROCm root this target uses for runtime builds."""
    return _paths.rocm_root(platform_dir)


def rocm_program_root() -> Path:
    """The system AMD ROCm program root this target uses."""
    return _paths.rocm_program_root()


def vulkan_sdk_dir(platform_dir: Path) -> Path:
    """The Vulkan SDK root this target uses for source builds."""
    return _paths.vulkan_sdk_dir(platform_dir)


def open_url(url: str) -> bool:
    """Open a URL through this target's desktop handoff."""
    return _desktop.open_url(url)


def execution_token() -> dict[str, bool] | None:
    """Read this target's process-token facts, or None when the target carries none."""
    return _execution.execution_token()


def execution_token_summary(token: Mapping[str, bool] | None) -> tuple[str, bool]:
    """Describe the token flags and whether they block local service operations."""
    return _execution.execution_token_summary(token)


def sandbox_refusal(application: str, token: Mapping[str, bool] | None) -> str:
    """The refusal message when the host token reports a confined sandbox."""
    return _execution.sandbox_refusal(application, token)


def assign_process_to_job(pid: int) -> None:
    """Attach a launched process to this target's kill-on-close ownership."""
    return _processes.assign_process_to_job(pid)


def assign_current_process_to_job() -> bool:
    """Best-effort attach of the current process to the target job."""
    return _processes.assign_current_process_to_job()


def allow_reuse_address() -> bool:
    """Whether a listening socket may reuse an address another listener held."""
    return TARGET != "windows"


def pid_alive(pid: int) -> bool:
    """Whether the pid is currently a live process on this target."""
    return _processes.pid_alive(pid)


def listening_pids(targets: set[str]) -> list[tuple[str, str]]:
    """(port, pid) pairs for listeners on the requested ports."""
    return _processes.listening_pids(targets)


kill_process_tree = _processes.kill_process_tree
kill_process_for_port = _processes.kill_process_for_port


def set_console_title(title: str) -> None:
    """Keep a shared console title stable when child servers change it."""
    return _launch.set_console_title(title)


launch_options = _launch.launch_options


def launcher_host() -> tuple[int, float] | None:
    """The dedicated launcher window hosting this process, when the target provides one."""
    return _launch.launcher_host()


def batch_shell_prefix() -> list[str]:
    """The target command prefix that runs a batch or shell script."""
    return _launch.batch_shell_prefix()


def hidden_process_options() -> dict[str, Any]:
    """Popen options that keep a captured helper hidden on this target."""
    return _launch.hidden_process_options()


def visible_console_options() -> dict[str, Any]:
    """Popen options that open a visible console window for an interactive child on this target."""
    return _launch.visible_console_options()


def executable_version_command(exe: Path) -> list[str] | None:
    """The target command that reports an executable version, when supported."""
    return _launch.executable_version_command(exe)


def make_executable(path: Path, mode: int | None = None) -> None:
    """Mark a downloaded or staged file executable on this target."""
    return _launch.make_executable(path, mode)


def binary_lookup_command() -> str:
    """The target command that resolves an executable name on PATH."""
    return _launch.binary_lookup_command()


def process_kill_command() -> str:
    """The target command that force-terminates a process by id."""
    return _launch.process_kill_command()


def background_process_options() -> dict[str, Any]:
    """Popen options for a detached background process on this target."""
    return _launch.background_process_options()


def build_tool_bin_dir() -> Path | None:
    """The target build-tool directory to prepend to PATH, if any."""
    return _launch.build_tool_bin_dir()


def launch_detached_build(name: str, command_text: str, argv: list[str], cwd: Path, base_dir: Path) -> None:
    """Open or start a detached native build terminal on this target."""
    return _launch.launch_detached_build(name, command_text, argv, cwd, base_dir)


def start_freehand_web(cli: Path, *, env: Mapping[str, str], cwd: str, log_path: Path) -> None:
    """Start the FreeHand web daemon outside the Workbench process lifetime."""
    return _launch.start_freehand_web(cli, env=env, cwd=cwd, log_path=log_path)


def gpu_memory_snapshot(pid: int | None = None) -> "GpuMemorySnapshot | None":
    """Snapshot adapter and optional process GPU memory for the chosen target."""
    return target_module("src.launchers.runtime", "gpu_memory").gpu_memory_snapshot(pid)


def adapter_gpu_memory_snapshot() -> "GpuMemorySnapshot | None":
    """Adapter-only snapshot from the target persistent counter when provided."""
    return target_module("src.launchers.runtime", "gpu_memory").adapter_gpu_memory_snapshot()


def igpu_memory_snapshot() -> "GpuMemorySnapshot | None":
    """Integrated GPU total memory snapshot when the target exposes a secondary adapter."""
    return target_module("src.launchers.runtime", "gpu_memory").igpu_memory_snapshot()


def gpu_process_usage() -> list[GpuProcessUsage]:
    """Per-process dedicated GPU memory rows in MB for the current target."""
    return list(target_module("src.launchers.runtime", "gpu_memory").gpu_process_usage())


def adapter_counter() -> "GpuAdapterCounter":
    """Create the target persistent adapter-only counter."""
    return target_module("src.launchers.runtime", "gpu_memory").adapter_counter()


def parse_adapter_counter(counter: "GpuAdapterCounter") -> "GpuMemorySnapshot | None":
    """Read a persistent-counter adapter sample into the shared snapshot shape."""
    return target_module("src.launchers.runtime", "gpu_memory").parse_adapter_counter(counter)


def parse_process_counter(counter: "GpuAdapterCounter", pid: int) -> "GpuMemorySnapshot | None":
    """Read a persistent-counter process sample into the shared snapshot shape."""
    return target_module("src.launchers.runtime", "gpu_memory").parse_process_counter(counter, pid)


def adapter_counter_source() -> str:
    """The evidence source label for persistent-counter adapter samples."""
    return str(target_module("src.launchers.runtime", "gpu_memory").ADAPTER_COUNTER_SOURCE)


def process_counter_source() -> str:
    """The evidence source label for persistent-counter process samples."""
    return str(target_module("src.launchers.runtime", "gpu_memory").PROCESS_COUNTER_SOURCE)


def autostart_python_path(root: Path) -> Path:
    """Path to the venv Python used by the platform autostart entry."""
    return _autostart.python_path(root)


def autostart_enable(root: Path, data_dir: Path, run: Callable[..., int]) -> int:
    """Register the target logon autostart."""
    return _autostart.enable(root, data_dir, run)


def autostart_disable(run: Callable[..., int]) -> int:
    """Remove the target logon autostart."""
    return _autostart.disable(run)


def autostart_data_volume_device(target: Path) -> Path | None:
    """The device node behind a removable data folder on this target, when one exists."""
    return _autostart.data_volume_device(target)


def autostart_mount_data(target: Path) -> bool:
    """Mount the removable volume behind a data folder when the target supports it."""
    return _autostart.mount_data(target)


def autostart_wait_for_data(target: Path, seconds: int) -> bool:
    """Wait until the data folder exists, mounting it when the target supports it."""
    return _autostart.wait_for_data(target, seconds)


__all__ = [
    "EXECUTABLE_SUFFIX",
    "HSA_LIBRARY_NAME",
    "SUPPORTED_TARGETS",
    "SYSTEM_ENV_KEYS",
    "TARGET",
    "UnsupportedPlatformError",
    "VENV_DIRECTORY_NAME",
    "adapter_counter",
    "adapter_counter_source",
    "adapter_gpu_memory_snapshot",
    "assign_current_process_to_job",
    "assign_process_to_job",
    "autostart_data_volume_device",
    "autostart_disable",
    "autostart_enable",
    "autostart_mount_data",
    "autostart_python_path",
    "autostart_wait_for_data",
    "background_process_options",
    "batch_shell_prefix",
    "binary_lookup_command",
    "build_tool_bin_dir",
    "codex_cli",
    "current_target",
    "ensure_directory_link",
    "executable_version_command",
    "execution_token",
    "execution_token_summary",
    "gpu_memory_snapshot",
    "gpu_process_usage",
    "igpu_memory_snapshot",
    "hidden_process_options",
    "hrx_runtime_environment",
    "kill_process_for_port",
    "kill_process_tree",
    "launch_detached_build",
    "launcher_host",
    "launch_options",
    "listening_pids",
    "make_executable",
    "open_url",
    "parse_adapter_counter",
    "parse_process_counter",
    "process_counter_source",
    "process_kill_command",
    "pid_alive",
    "python_platform",
    "rocm_dist_dir",
    "rocm_program_root",
    "sandbox_refusal",
    "set_console_title",
    "target_module",
    "ubuntu_release_version",
    "vulkan_sdk_dir",
    "windows_tool_paths",
]
