# Linux setup and validation

Setup and live validation for the Linux branches, in one place. As of 2026-12-10 nothing here has
run on Linux. The conversion is code-complete and tested on Windows with the platform patched. The
[platform matrix](../../scripts/download/frameworks/PLATFORMS.md) covers per-family platform claims, and
each catalog entry covers its asset pattern and deferral.
Work records live in [linux_work.yaml](../../scripts/config/shared/linux/linux_work.yaml).

## Setup

### Target: Linux Mint 27 "Adrien"

- Stable 2026-12-18 on an Ubuntu 26.04 LTS base (Linux 7.0, Cinnamon 6.8 with Wayland), supported
  to 2031. Mint 22.3 "Zena" (Ubuntu 24.04, support to April 2029) stays the fallback.
- ROCm 7.14.1 lists Ubuntu 26.04 for the RX 7000 series. Upstream Linux assets checked 2026-12-10
  name Ubuntu 24.04 where they name a version (sd.cpp) and stay generic elsewhere. Recheck 26.04
  naming and a clean install during validation.

### Where to run it

- WSL2 first, native Mint for the GPU items.
- WSL2 (Ubuntu 24.04) proves shells, downloads and process modes, and ROCm 7.2.1 supports this card
  there through librocdxg over DXCore.
- It does not prove the Linux GPU stack: there is no `/dev/kfd` .
- DXG reserves VRAM before workloads, and Vulkan is Dozen over D3D12 at Vulkan 1.2, below the
  Vulkan 1.3 plus buffer device address the repo's Vulkan builds require.
- WSL2 numbers are evidence about WSL2, not Linux.

Native Mint 27 (dual boot, or a spare SSD from the UEFI menu) runs checklist items 4, 5 and 6.
It is also the only place system ROCm, RADV Vulkan and the apt
eSpeak NG package exist as a Linux user has them.

### Shared data on one PC

One checkout per operating system, one shared `data/` folder. Weights are plain files that read the
same on both, so they sit on a shared partition and each checkout sets `AI_DATA_DIR` to it. Measured
2026-12-10: weights under `huggingface` and `videogen` total 202 GiB in 97 files. Everything in
`data/` shares too, except two Windows SDK folders.

Shared: weights, benchmark corpora and outputs, voices, `data/.env`.
Per operating system: `.venv`, `frameworks/` installs (Windows binaries against Linux ELF),
`data/windows/ROCm` (a 9.5 GiB Windows dist, against the system ROCm on Linux) and
`data/windows/VulkanSDK`.

A shared NTFS partition works for both operating systems. Linux loses exec bits and symlinks there,
which weights do not need. In WSL2, clone inside the Linux home and set `AI_DATA_DIR` to the shared
folder, not under `/mnt/`.

### Reuse and recreate

- Reuse as-is: the whole shared `data/`, weights and corpora included, plus `data/.env` and the
  local overlay.
- Recreate per operating system: the clone itself, on ext4 (never NTFS: scripts need exec bits),
  then `uv sync` for `.venv`.
- Recreate too: `frameworks/` installs through `update_frameworks.sh`, the hooks (they self-install
  on the first commit), tool caches under `runs/`, and any compiled builds.
- `runs/` and `trash/` stay with their checkout. Session state and sqlite files do not belong on
  shared NTFS.

## Validation

1. After a clone, one `.sh` entry runs end to end with its exit code propagated, and the pre-commit
   hooks run (they need `uv` on PATH).
2. The scoped review gate and the model-free suite pass, per [checks](../../.agents/rules/CHECKS.md).
3. One download per family picks the Linux asset and passes its version probe: llama.cpp, Lemonade,
   sd.cpp, KoboldCpp, Parakeet, speech.cpp, NeMo, FunASR, GAIA, jscpd, CodeCharta, omp, sccache.
4. HRX prebuilt: the Ubuntu ROCm tarball downloads and unpacks, `llama-server --list-devices` lists
   HRX, the performance probe runs, and the runtime installs. See [HRX limits](../../scripts/config/llamacpp/windows/HRX.md).
5. ComfyUI launches through `launch_comfyui.sh` on ROCm, with GPU detection and package sync.

### One small native build

6. One small native build against the system ROCm (`/opt/rocm`, or `AMD_ROCM_ROOT`): a Whisper
   Vulkan toolchain or an `rdna_build` configure.
7. Process modes behave as on Windows: an independent launch outlives its launcher, a bound launch
   dies with it, and `kill_all_services` works.
8. Evidence is recorded with its context (distro, kernel, ROCm, date) in the
   owners above: the matrix's tested column and the component guides.

## Deferred on Linux

No Linux path yet. The catalog entry's `deferred_reason` covers the detail:

- AudioCpp Vulkan and ROCm releases: upstream Windows assets only, so Linux needs a source build path.
- eSpeak NG MSI unpack: Linux uses the system eSpeak NG package.
- MeCab portable provisioning: reads the Windows wheel only.
- ComfyUI vendor updater: a Windows batch script.
