# Linux validation

The remaining Linux work, in one place: the target distribution and the live checks that prove the
Linux branches. As of 2026-12-10 nothing here has run on Linux. The conversion is code-complete and
tested on Windows with the platform patched. Shells, asset downloads, ROCm and GPU behavior are
unproven until a live run. The [platform matrix](../scripts/download/frameworks/PLATFORMS.md) owns
per-family platform claims, and each catalog entry owns its asset pattern and deferral.

## Target: Linux Mint 22.3 "Zena"

- Released 2026-01-13 on an Ubuntu 24.04 LTS base, supported to April 2029, and the newest stable
  Mint as of November 2026.
- Upstream Linux assets checked 2026-12-10 name Ubuntu 24.04 where they name a version (sd.cpp) and
  stay generic elsewhere (llama.cpp, Lemonade).
- ROCm supports the RX 7800 XT on Ubuntu 24.04.4 in both the 7.2.x line and 7.14.x.

Mint 27 "Adrien" (Ubuntu 26.04 base) reached beta on 2026-11-27 with stable expected in late Dec
2026 - early Jan 2027. Recheck it as a second target once stable. ROCm 7.14.1 already lists Ubuntu
26.04 for the RX 7000 series, so the open questions are upstream assets naming 26.04 and a clean
install. Until then 22.3 is the target, because validation should prove this repo's Linux paths, not
the newest base.

## Where to run it

WSL2 first, native Mint for the GPU items. WSL2 (Ubuntu 24.04) proves the shells, gate, downloads
and process modes cheaply, and ROCm 7.2.1 supports this card there through the librocdxg translation
layer over DXCore. It does not prove the Linux GPU stack. WSL2 has no `/dev/kfd`, so KFD-dependent
tooling is unavailable, DXG reserves VRAM before any workload starts, and Vulkan there is Mesa's
Dozen driver translating to D3D12 at Vulkan 1.2, below the Vulkan 1.3 plus buffer device address
this repo's Vulkan builds require. Numbers from WSL2 are evidence about WSL2, not about Linux.

Native Mint 22.3 (dual boot, or a spare SSD booted from the UEFI menu) is where checklist items 4, 5
and 6 run and where anything measured is recorded. It is also the only place the system ROCm at
`/opt/rocm`, RADV Vulkan and the apt eSpeak NG package exist as they would for a Linux user.

## Checklist

1. After a clone, one `.sh` entry runs end to end (shared runner, exit code propagated) and the
   pre-commit hooks run, which need `uv` on PATH.
2. The scoped review gate and the model-free suite pass, per [checks](../.agents/CHECKS.md).
3. One download per family picks the Linux asset and passes its version probe: llama.cpp, Lemonade,
   sd.cpp, KoboldCpp, Parakeet, speech.cpp, NeMo, FunASR, GAIA, jscpd, CodeCharta, omp, sccache.
4. HRX prebuilt: the Ubuntu ROCm tarball downloads and unpacks, `llama-server --list-devices` lists
   HRX, the performance probe runs, and the runtime installs. See [HRX limits](../scripts/config/llamacpp/HRX.md).
5. ComfyUI launches through `launch_comfyui.sh` on ROCm: GPU detection, tracked-package sync with
   Linux library names, and startup.
6. One small native build against the system ROCm (`/opt/rocm`, or `AMD_ROCM_ROOT`): a Whisper
   Vulkan toolchain or an `rdna_build` configure.
7. Process modes behave as on Windows: an independent launch outlives its launcher, a bound launch
   dies with it, and `kill_all_services` works.
8. Evidence is recorded with its context (distro, kernel, ROCm and framework versions, date) in the
   owners above: the matrix's tested column and the component guides.

## Deferred on Linux

No Linux path yet. The catalog entry's `deferred_reason` owns the detail:

- AudioCpp Vulkan and ROCm releases: upstream Windows assets only, so Linux needs a source build path.
- eSpeak NG MSI unpack: Linux uses the system eSpeak NG package.
- MeCab portable provisioning: reads the Windows wheel only.
- Handy portable install: the Linux AppImage has no silent portable install here.
- ComfyUI vendor updater: a Windows batch script.
