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
