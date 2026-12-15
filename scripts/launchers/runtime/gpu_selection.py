"""Which GPU an engine may use: resolve the tracked discrete adapter from the engine's own device list.

The standard is the same for every launcher: no tracked file stores a device ordinal, which is only a
position in one runtime's enumeration order. A launcher asks its own binary for the list, matches the name
from `config/shared/hardware.py`, and passes the returned id or index. A missing adapter fails the launch
falling back to index 0 would silently select the integrated GPU.

llama.cpp on Vulkan: `  Vulkan0: AMD Radeon RX 7800 XT (16368 MiB, 15408 MiB free)`

llama.cpp on ROCm/HIP: `  ROCm0: AMD Radeon RX 7800 XT (16368 MiB, 16222 MiB free)`

sd.cpp: `Vulkan0\\tAMD Radeon RX 7800 XT`, printed after its `ggml_vulkan: Found n devices` block

audio.cpp: `Vulkan:0 "AMD Radeon RX 7800 XT" [GPU]`
"""

import argparse
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.config.shared import hardware

LIST_TIMEOUT_S = 120
LLAMA_DEVICE = re.compile(r"^\s+(Vulkan\d+): (.+?) \(\d+ MiB", re.MULTILINE)
HIP_DEVICE = re.compile(r"^\s+(ROCm\d+): (.+?) \(\d+ MiB", re.MULTILINE)
SD_DEVICE = re.compile(r"^(Vulkan\d+)\t(.+?)\s*$", re.MULTILINE)
AUDIO_DEVICE = re.compile(r'^Vulkan:(\d+) "(.+?)" \[', re.MULTILINE)


@dataclass(frozen=True)
class Device:
    """One listed device: the id an engine takes, its position there, and the adapter name."""

    id: str
    name: str
    index: int


def _device_index(device_id: str) -> int:
    """The number in a device id: `Vulkan0` and `ROCm0` both mean position 0."""
    return int("".join(character for character in device_id if character.isdigit()))


def devices(text: str) -> list[Device]:
    """Every GPU adapter a listing names, in the engine's own order."""
    for pattern in (LLAMA_DEVICE, HIP_DEVICE, SD_DEVICE):
        listed = [
            Device(match.group(1), match.group(2).strip(), _device_index(match.group(1)))
            for match in pattern.finditer(text)
        ]
        if listed:
            return listed
    return [Device(f"Vulkan{index}", name.strip(), int(index)) for index, name in AUDIO_DEVICE.findall(text)]


def discrete_from_listing(text: str) -> Device:
    """The listed device whose name is the tracked discrete adapter. A missing one is an error."""
    wanted = hardware.discrete_gpu().lower()
    listed = devices(text)
    for device in listed:
        if wanted in device.name.lower():
            return device
    available = ", ".join(f"{device.id}: {device.name}" for device in listed) or "none"
    raise RuntimeError(f"the engine did not list {hardware.discrete_gpu()}; available: {available}")


@lru_cache(maxsize=32)
def _listing(binary: Path) -> str:
    result = subprocess.run(
        [str(binary), "--list-devices"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=LIST_TIMEOUT_S,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"{binary} --list-devices exited {result.returncode}: {result.stderr.strip()}")
    return result.stdout


def device_for_binary(binary: Path) -> Device:
    """The device this binary must be told to use, resolved from its own `--list-devices`."""
    return discrete_from_listing(_listing(binary))


def discrete_device_id(binary: Path) -> str:
    """The device id (VulkanN or ROCmN) for the tracked discrete adapter."""
    return device_for_binary(binary).id


def discrete_index(binary: Path) -> int:
    """The tracked adapter's position in this binary's own list, for a command that takes a number."""
    return device_for_binary(binary).index


def _llamacpp_peer(build: str) -> Path:
    """A llama.cpp binary that can list devices, for engines that cannot list their own.

    Every ggml binary on this machine reads the same Vulkan loader and ICD, so they enumerate the
    adapters in one order. A startup log from whisper or parakeet confirms the same first device.
    """

    return base_cfg.LLAMACPP_BUILDS[build].bin_dir / project_cfg.exe_name("llama-server")


def vulkan_peer_id() -> str:
    """The discrete adapter's Vulkan id as the shared ggml stack lists it."""
    return discrete_device_id(_llamacpp_peer("vulkan"))


def vulkan_peer_index() -> int:
    """The discrete adapter's Vulkan index, for a command that takes a number."""
    return _device_index(vulkan_peer_id())


def rocm_peer_index() -> int:
    """The discrete adapter's HIP index, for a build that hides the iGPU with HIP_VISIBLE_DEVICES."""
    peer = _llamacpp_peer("rocm-lemonade")
    return _device_index(discrete_device_id(peer))


def resolve_env(env: Mapping[str, str | None]) -> dict[str, str]:
    """Resolve the device variables that an engine reads from the environment instead of its argv."""
    resolved = {key: value for key, value in env.items() if value is not None}
    if resolved.get("PARAKEET_DEVICE", "cpu") != "cpu":
        resolved["PARAKEET_DEVICE"] = vulkan_peer_id()
    if "HIP_VISIBLE_DEVICES" in resolved:
        resolved["HIP_VISIBLE_DEVICES"] = str(rocm_peer_index())
    return resolved


def main(arguments: list[str] | None = None) -> int:
    """Print the resolved device per engine binary. Exit 1 when one cannot find the discrete adapter."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binaries", nargs="+", help="engine executables that support --list-devices")
    options = parser.parse_args(arguments)
    failed = False
    for name in options.binaries:
        try:
            device = device_for_binary(Path(name))
        except (OSError, RuntimeError) as error:
            print(f"[FAIL] {name}: {error}")
            failed = True
        else:
            print(f"[OK] {name}: {device.id} (index {device.index}) {device.name}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
