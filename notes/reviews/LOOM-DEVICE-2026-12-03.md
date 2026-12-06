# Loom never admits the AMD GPU on Windows

Dated evidence, 2026-12-03, this machine: RX 7800 XT plus an integrated GPU, Windows 11 build 26300,
Adrenalin 32.0.32029.2010. Loom 0.3.0, published 2026-11-21.

## What happens

```
loom-run --list_devices=amdgpu    no devices
loom-run --list_devices=rdna      no devices
loom-run --list_devices=vulkan    vulkan://GPU-000000000300..., vulkan://GPU-000000001100...
```

Every short device form fails the same way. Only the exact identity URI reaches a different message:

```
loom-serve --device=amdgpu       NOT_FOUND; no AMD endpoint matches the selected family and path
                                 (runtime/src/iree/hal/driver/amd/driver.c:844)
loom-serve --device=amdgpu://id/0000000000013aac5019af7f00000000
                                 UNAVAILABLE; AMD endpoint 'AMD Radeon RX 7800 XT' is not available
                                 in scheme 'amdgpu' (driver.c:835)
```

`amdgpu`, `amdgpu://0`, `amdgpu://1`, `rdna`, `rdna://0` and `rdna://1` were all tried.
`HIP_VISIBLE_DEVICES` and `ROCR_VISIBLE_DEVICES` set to 0 or 1 change nothing.

## Device access works

- `amdf-info --device=rdna://1 --activate` returns `Activation: OK` on the RX 7800 XT (60 CUs, 15.8 GiB).
- `amdf-info --device=rdna://0 --activate` returns `Activation: OK` on the integrated adapter.
- `amdf-info --format=json --details`, with and without `--activate`, reports `queue_families: []` and
  `queue_placements: []` for both adapters.
- HIP's `hipInfo` lists the RX 7800 XT as `gfx1101` and the iGPU as `gfx1036`. Libamdf calls the same card
  `gfx1102`.

## Model side

The two public ports that can be tried are AMDGPU-targeted, so they fail for the model rather than the device:

- 0.5B chat port, on `vulkan` and on `task`: `LOWERING/045: select-templates cannot resolve template.apply
  against template family <sel11_g_attention_split>: target_mismatch`, after 0.3 s.
- 0.6B embedding card: the standalone `serve/loom-serve.exe` answers `input format 'cxx' is not linked into
  this tool`; the wheel's `sdk/bin/loom-serve.exe` links the importer and then answers `TARGET/052: ...
  target record '@qwen3_embedding.array' is incompatible with specialization target
  'spirv-vulkan1.3-bda-profile'`.

## Upstream support and reports

The targets page lists RDNA 3 `gfx1100`-`gfx1103` as a primary supported family running natively on Windows,
and calls Loom a tech preview. Its own line separates the questions: "Discovery is distinct from execution
permission and driver compatibility."

Nothing is filed. No open report matches zero discovered `amdgpu` devices while `amdf-info` activates the
same card. The nearest are [#3610](https://github.com/ROCm/hrx-system/issues/3610), where libamdf sees
hardware the HAL refuses, and [#3543](https://github.com/ROCm/hrx-system/issues/3543), where a Windows
desktop on the same GPU resets the driver.

## Reading

Device access is not the fault. libamdf activates the card but publishes no queue families, and the HAL
refuses the endpoint by name (`not available in scheme`) rather than failing to find it. With no queues to
serve with, admission has nothing to grant. That is one fault in the libamdf-backed AMD HAL on Windows. The
model-side errors are separate and expected for AMDGPU-only ports.

## Reproduce

```powershell
python -m scripts.benchmarks.inference_engines.loom_probe --device amdgpu
python -m scripts.benchmarks.inference_engines.loom_probe --device vulkan
python -m scripts.benchmarks.inference_engines.retest_llm_engines --set broken
```

The probe returns on `registration: failed`, so a broken port costs about a second.

## Evidence

- Broken retest report: `runs/benchmarks/inference_engines/retest/broken/2026-12-03/1796334948168588000/report.json`.
- `amdf-info` capture: `amdf-info --device=rdna://1 --activate --details --format=json`.
- Probe and server logs are in the run state temp folder and are pruned. The commands above recreate them.
