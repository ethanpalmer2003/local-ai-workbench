# hipfire on native Windows

Date: 2026-12-09. Host: Windows 11 26300, RX 7800 XT (`gfx1101`), Adrenalin 26.11.2. Engine: hipfire
v0.4.8, tag `b5fd621`. Toolchain: Rust 1.100.1 MSVC, HIP SDK 7.2.3 (`hipcc` 7.2.60201, clang 21),
extracted from the local MSI cache to `C:\hip-sdk\7.2`.

## Result

The native Windows build does not link. `cargo build --release -p hipfire-daemon` reports five
unresolved externals:

| Symbol | Object |
| --- | --- |
| `clock_gettime` | `hipfire-arch-qwen4` `expert_unit_tail_rank::note_call` |
| `mmap` | `rdna-compute` `replay::debug_force_evict_start` |
| `madvise` | `rdna-compute` `replay::debug_force_evict_start` |
| `dlopen` | `rdna-compute` `replay::debug_force_evict_start` |
| `dlsym` | `rdna-compute` `replay::debug_force_evict_start` |

The calls are POSIX and are not behind `cfg(unix)` in v0.4.8. `link.exe` ends with
`fatal error LNK1120: 5 unresolved externals`.

Upstream fails the same way. CI run
[45667594631](https://github.com/warpfront/hipfire/actions/runs/45667594631), job
`Windows MSVC (no GPU)`, step `Build native CLI and daemon (MSVC)` is red on the
`Merge v0.4.8 into master` commit.

## What this means

Native Windows is broken at link, before any GPU work. It is not a local toolchain, HIP SDK or card
fault. WSL2 is still untested. A local patch can guard the five calls, but the result would no longer
be a v0.4.8 build.

## Evidence

Installer log: `runs/state/temp/hipfire-install3.log`, stderr
`runs/state/temp/hipfire-install3.log.err`. The installer stopped at
`daemon source build failed` after the linker errors above. The SDK repair route failed with MSI
error 1603, but the cached MSIs extract with `msiexec /a`, which is how `hipcc` was restored.

## Local guard

Two edits made the tag link: a no-op `debug_force_evict_start` on non-Unix, and a `SystemTime` fallback
for `monotonic_ns`. Both are non-production diagnostics. `cargo build --release -p hipfire-daemon -p
hipfire-cli` then returned 0 in 2m37s.

`diag` reported `gfx1101`, HIP 7.2, 16,222 MiB free, loading `C:\hip-sdk\7.2\bin\amdhip64_7.dll`.
`fit qwen3.5:4b` at 8192 was fully resident at 2.4 GiB, with the legacy-KV verdict UNDETERMINED.

The first-party `windows-check.ps1` pulled `qwen3.5:0.8b` (0.55 GB, 16.4 s), ran one generation (exit
0, 64 tokens, `finish_reason: length`, empty content because the whole budget went into the thinking
span) and a bench (decode 390.9 tok/s, prefill 4115.2, TTFT 5.8 ms). A second run with `-n 256` still
returned empty content. That is the model's thinking span, not a serving failure.

## Decision

Parked. The smoke used a hipfire registry tag, not a model from this host's set. Gemma 4 E4B, the
Kobold and language model, has no hipfire artifact, and Qwen4 is GGUF-only and outside the admitted
GGUF-native arch. The Kobold stack stays on llama.cpp. Revisit when hipfire publishes a Qwen4-35B-A3B
artifact or runs the Unsloth GGUF.
