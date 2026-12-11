# Linux setup and validation

Setup and live validation for the Linux branches, in one place. As of 2026-12-10 nothing here has
run on Linux. The conversion is code-complete and tested on Windows with the platform patched. The
[platform matrix](../scripts/download/frameworks/PLATFORMS.md) owns per-family platform claims, and
each catalog entry owns its asset pattern and deferral.

## Setup

### Target: Linux Mint 22.3 "Zena"

- Released 2026-01-13 on an Ubuntu 24.04 LTS base, supported to April 2029, and the newest stable
  Mint as of November 2026.
- Upstream Linux assets checked 2026-12-10 name Ubuntu 24.04 where they name a version (sd.cpp) and
  stay generic elsewhere.
- ROCm supports the RX 7800 XT on Ubuntu 24.04.4 in both the 7.2.x line and 7.14.x.

Mint 27 "Adrien" (Ubuntu 26.04 base) reached beta on 2026-11-27, with stable expected in late Dec
2026 - early Jan 2027. Recheck it once stable. ROCm 7.14.1 already lists Ubuntu
26.04 for the RX 7000 series, so the open questions are upstream assets naming 26.04 and a clean
install. Until then 22.3 is the target. Validation should prove this repo's Linux paths, not the
newest base.

### Where to run it

WSL2 first, native Mint for the GPU items. WSL2 (Ubuntu 24.04) proves shells, downloads and process
modes, and ROCm 7.2.1 supports this card there through librocdxg over DXCore. It does not prove the
Linux GPU stack: no `/dev/kfd`, DXG reserves VRAM before workloads, and Vulkan is Dozen over D3D12
at Vulkan 1.2, below the Vulkan 1.3 plus buffer device address the repo's Vulkan builds require.
WSL2 numbers are evidence about WSL2, not Linux.

Native Mint 22.3 (dual boot, or a spare SSD from the UEFI menu) runs checklist items 4, 5 and 6.
It is also the only place system ROCm, RADV Vulkan and the apt
eSpeak NG package exist as a Linux user has them.

### Shared data on one PC

One checkout per operating system, one `data/` folder. Weights are plain files that read the same
on both, so they sit on a shared partition and each checkout's `data/` links to it. Measured
2026-12-10: weights under `huggingface` and `videogen` total 202 GiB in 97 files. Everything else
shares too, except two Windows SDK folders.

Shared: weights, benchmark corpora and outputs, voices, `data/.env`.
Per operating system: `.venv`, `frameworks/` installs (Windows binaries against Linux ELF),
`data/windows/ROCm` (a 9.5 GiB Windows dist, against the system ROCm on Linux) and
`data/windows/VulkanSDK`.

A shared NTFS partition works for both operating systems. Linux loses exec bits and symlinks there,
which weights do not need. In WSL2, clone inside the Linux home and link `data/` to the shared
folder, not under `/mnt/`.

## Validation

1. After a clone, one `.sh` entry runs end to end with its exit code propagated, and the pre-commit
   hooks run (they need `uv` on PATH).
2. The scoped review gate and the model-free suite pass, per [checks](../.agents/CHECKS.md).
3. One download per family picks the Linux asset and passes its version probe: llama.cpp, Lemonade,
   sd.cpp, KoboldCpp, Parakeet, speech.cpp, NeMo, FunASR, GAIA, jscpd, CodeCharta, omp, sccache.
4. HRX prebuilt: the Ubuntu ROCm tarball downloads and unpacks, `llama-server --list-devices` lists
   HRX, the performance probe runs, and the runtime installs. See [HRX limits](../scripts/config/llamacpp/HRX.md).
5. ComfyUI launches through `launch_comfyui.sh` on ROCm, with GPU detection and package sync.
6. One small native build against the system ROCm (`/opt/rocm`, or `AMD_ROCM_ROOT`): a Whisper
   Vulkan toolchain or an `rdna_build` configure.
7. Process modes behave as on Windows: an independent launch outlives its launcher, a bound launch
   dies with it, and `kill_all_services` works.
8. Evidence is recorded with its context (distro, kernel, ROCm, date) in the
   owners above: the matrix's tested column and the component guides.

## Deferred on Linux

No Linux path yet. The catalog entry's `deferred_reason` owns the detail:

- AudioCpp Vulkan and ROCm releases: upstream Windows assets only, so Linux needs a source build path.
- eSpeak NG MSI unpack: Linux uses the system eSpeak NG package.
- MeCab portable provisioning: reads the Windows wheel only.
- Handy portable install: the Linux AppImage has no silent portable install here.
- ComfyUI vendor updater: a Windows batch script.
