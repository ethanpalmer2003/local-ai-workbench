# Linux setup and validation

Linux setup and validation. As of 2026-12-30 the Linux Mint checkout runs workbench, autostart and
harness guards. framework installs and model runs remain open.
[Platform matrix](../../scripts/download/frameworks/PLATFORMS.md) covers per-family claims. records:
[linux_work.yaml](../../scripts/config/shared/linux/linux_work.yaml).

## Setup

### Target: Linux Mint 27 "Adrien"

- Stable 2026-12-18 on Ubuntu 26.04 LTS (Linux 7.0, Cinnamon 6.8 Wayland), supported to 2031.
  Mint 22.3 "Zena" is the fallback.
- ROCm 7.14.1 lists Ubuntu 26.04 for RX 7000. assets checked 2026-12-10 name Ubuntu 24.04
  for sd.cpp and stay generic elsewhere. Recheck naming during validation.

### Where to run it

- WSL2 (Ubuntu 24.04) proves shells, downloads and process modes. ROCm 7.2.1 runs via librocdxg over
  DXCore. It lacks `/dev/kfd`, DXG reserves VRAM, and Vulkan is Dozen over D3D12 at 1.2, below the 1.3
  plus buffer device address requirement. WSL2 numbers describe WSL2, not Linux.
- Native Mint 27 (dual boot or spare SSD from UEFI) runs checklist items 4-6 and alone exposes
  system ROCm, RADV Vulkan and apt eSpeak NG natively.

### Shared data on one PC

One checkout per OS shares `data/` through `AI_DATA_DIR`. Weights read the same (2026-12-10:
`huggingface` and `videogen` total 202 GiB in 97 files). Shared: weights, corpora, outputs, voices
and `data/.env`. Per OS: `.venv`, `frameworks/`, `data/windows/ROCm`, `data/windows/VulkanSDK`.
Shared NTFS works. Linux loses exec bits and symlinks, which weights do not need. In WSL2,
clone inside Linux home and point `AI_DATA_DIR` at the shared folder, not `/mnt/`.

### Reuse and recreate

- Reuse: shared `data/`, weights, corpora and the local overlay.
- Recreate per OS: the ext4 clone (never NTFS. scripts need exec bits), then `uv sync`.
- Recreate too: `frameworks/` through `update_frameworks.sh`, hooks (self-install on first commit),
  caches under `runs/` and compiled builds. `runs/` and `trash/` stay with their checkout. session
  state and sqlite files stay off shared NTFS.

## Running on Linux now

Done on Linux Mint 27, 2026-12-30:

- `.venv` matches `uv.lock` (`bat/linux/models/sync_python_env.sh`). `ai-workbench.service` is the
  enabled systemd user unit bound to `0.0.0.0:5099` on the LAN, carrying `AI_DATA_DIR`, waiting for
  the mount, with `KillMode=process` so restarts leave harness sessions and FreeHand up.
- Harness guards run under bash: `cd`-prefixed recursive scans are allowed, pytest shell redirections
  do not count as targets, and workspace containment picks path flavor.
- Workbench reads shared data outside the checkout: evidence paths, log rows, review config, cleanup
  prefixes and commit-hook exclusions no longer call `relative_to` against the checkout.
- The Memory tab reads adapter VRAM and RAM from amdgpu sysfs (`mem_info_vram_used/total`) without
  ROCm tools. Runtime errors show in an error bar. the header stage table renders.
- FreeHand opens from `~/Desktop/FreeHand.desktop`: wrapper waits for workbench, calls
  `start_nonlocal`, opens `http://127.0.0.1:5100/`. No Linux Electron build exists.
- Framework defaults are shared with Windows. Linux leaves videogen empty because ComfyUI ROCm is
  Windows-only, and records the AudioCpp defaults as known inactive (upstream Windows assets only).

## What is left

- Install Linux frameworks (`bat/linux/update_frameworks.sh`). until then ASR rows are unavailable
  and no model runs.
- Steps 2-8: model-free suite and scoped gate, download probes, HRX tarball, one native build,
  process modes, owner evidence.
- Per-process VRAM rows need `rocm-smi` or `amd-smi`. sysfs reports adapter totals only.
- Autostart skips harness web servers. FreeHand is a desktop shortcut. Decide whether Linux should
  autostart them like Windows. Deferred entries unchanged.

## Validation

1. Clone: one `.sh` entry runs end to end with its exit code propagated. pre-commit hooks run (needs
   `uv` on PATH).
2. Scoped review gate and model-free suite pass, per [checks](../../.agents/rules/CHECKS.md).
3. One download per family picks its Linux asset and passes its version probe.
4. HRX: Ubuntu ROCm tarball unpacks, `llama-server --list-devices` lists HRX, performance probe runs,
   runtime installs ([limits](../../scripts/config/llamacpp/windows/HRX.md)).
5. ComfyUI ROCm stays Windows-only for now (no Linux launcher or mirror).

### One small native build

6. One native build against system ROCm (`/opt/rocm` or `AMD_ROCM_ROOT`): Whisper Vulkan or
   `rdna_build`.
7. Process modes match Windows: independent launch outlives its launcher, bound launch dies with it,
   `kill_all_services` works.
8. Evidence records distro, kernel, ROCm and date in the matrix and component guides.

## Deferred on Linux

No Linux path yet. each catalog `deferred_reason` covers the detail:

- AudioCpp Vulkan/ROCm: upstream Windows assets only. Linux needs a source build.
- eSpeak NG MSI unpack: Linux uses the system package.
- MeCab portable provisioning: Windows wheel only.
- ComfyUI ROCm: Windows-only framework; its launcher pair and vendor updater have no Linux path.
