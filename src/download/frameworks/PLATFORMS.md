# Framework platform matrix

- What each installed family targets, and what this machine actually ran.
- Nothing here has run on Linux yet.
- [Linux setup and validation](../../../docs/linux/SETUP-AND-VALIDATION.md) covers the target and
  setup.
- `Windows` means the installed artifact is a Windows binary, `any` means the package itself is not
  bound to an OS, and `Windows and Linux` means the catalog selects the matching upstream asset per
  OS.
- A row marked `not established` is a claim nobody here tested: read the component guide before
  relying on it.


## LLM engine status and

LLM engine status and verdict:
[GENERATED-LLM-ENGINES.md](../../benchmarks/inference_engines/GENERATED-LLM-ENGINES.md).

| Family | Class | GPU / accelerator | Tested here |
| --- | --- | --- | --- |
| llama.cpp Vulkan | Windows and Linux, any GPU | A Vulkan 1.3 device with buffer device address | RX 7800 XT (gfx1102). B12363 is the last build that survives long prefill |
| llama.cpp ROCm (Lemonade) | Windows and Linux, AMD | AMD `gfx110X`. A visible Ryzen iGPU must be hidden | RX 7800 XT at 51-56 tok/s |
| llama.cpp RDNA build with rdna-boosts | Windows, AMD | RDNA3/RDNA4 compiled with ROCm and the Visual Studio toolchain, `gfx1101` by default | Built for ROCm and Vulkan 2026-11-20. Both slower than the plain Vulkan default, so parked and archived |
| HRX (hrx-system, HRX llama.cpp fork, rocm-systems) | Windows, AMD | AMD, source trees compiled by hand | Deferred. See [upstream](../../../docs/UPSTREAM-INDEX.md) |
| sccache | Windows and Linux, CPU | none | Compiler cache for the RDNA build |
| AudioCpp Vulkan | Windows and Linux, any GPU | Vulkan 1.3 | Active speech runtime on Windows. Ubuntu x64 asset published, not run here |
| AudioCpp ROCm | Windows and Linux, AMD | AMD `gfx1101` | Active speech runtime on Windows. Ubuntu x64 asset published, not run here |
| eSpeak NG, MeCab | any, CPU | none | Text processing for speech |
| Parakeet CPU | Windows and Linux, CPU | none | Streaming passes |
| Parakeet Vulkan | Windows and Linux, any GPU | Vulkan | Streaming Vulkan crashes upstream |
| Whisper Vulkan (built) | Windows, any GPU | Vulkan | Source build in use. The prebuilt entry is parked |

## NeMo-Speech.cpp, speech.cpp, FunASR |

| Family | Class | GPU / accelerator | Tested here |
| --- | --- | --- | --- |
| NeMo-Speech.cpp, speech.cpp, FunASR | Windows and Linux, any GPU | Vulkan | Candidate engines |
| Loom SDK, `loom-serve`, `amdf-info` | Windows and Linux, AMD or Vulkan | AMD through libamdf (`rdna`), or a Vulkan 1.3 device | 0.3.0 on 2026-12-10: `amdf-info` activates `rdna://0` and `rdna://1` (RX 7800 XT, gfx1102, 15.8 GiB), `loom-run --list_devices=amdgpu` lists none while `=vulkan` lists two, so `loom-serve` finds no AMD endpoint |
| Strata | Windows app, AMD | RX 7000/9000 series or Ryzen AI Max | Serves the 27B benchmark arm on ROCm |
| RustingStrata | Removed | Removed from Linux and Windows installs after worse performance than PolyStrata and Strata | 2026-12-26 at 131072/Q8 PLE: Vulkan 81.5 decode / 872 prefill. release row retained for explicit `--reinstall` |
| Project Maya | Windows, Linux and experimental macOS. NVIDIA, AMD (Linux), Intel Arc preview and CPU | CUDA, HIP, SYCL, Metal, CPU. Source checkout not installed | Not run here. Qwen4 runs on `maya-qwen4moe` directly from GGUFs, with no conversion. Qwen4 itself is not supported on macOS |
| PolyStrata | Windows and Linux, AMD or NVIDIA, plus macOS Apple Silicon (Metal) | `strata-poly`: CUDA or HIP for Qwen4. Source checkout managed here | Tested 2026-12-26: 88.5 tok/s decode, 2080 tok/s 42K prefill, 99.9% reuse |
| Carnelian | Linux, AMD | RX 7900 XTX fork of Strata. ROCm/HIP | Not run here. gfx1101 build and `./bench.sh` comparison are queued |
| Crimson | Linux, AMD | Rust/Vulkan engine for RDNA3. RX 7900 XTX main target, RX 7800 XT experimental | Not run here. Qwen4-35B-A3B runs from Unsloth GGUFs |
| KoboldCpp | Windows and Linux, CPU | none (the `nocuda` build) | Language practice |
| sd.cpp ROCm | Windows and Linux, AMD | AMD | Image generation |
| sd.cpp Vulkan | Windows and Linux, any GPU | Vulkan | Image generation |
| ComfyUI ROCm | Windows, AMD | AMD | Media generation |
| Avalon | Uninstalled | Windows HIP build lost the paired screen. Linux HRX runtime `hrx-avalon-1222` remains untested | Windows HIP screen was 27.6-34.1 tok/s decode, 61-65 prefill. Linux HRX route: `AVALON_HRX=1` with `libamdhip64.so.7` |
| Pi, Codex | any, CPU | none | Coding clients over HTTP |
| Oppi | any, CPU | none | Pi extension harness over HTTP |
| FreeHand | Windows app, CPU | none | Coding client over HTTP, built from source |
| Benchmark harnesses, `club-rdna16` | any, CPU | none | Corpus and metrics only |

Two rules keep a row honest:

- `Class` names what the artifact requires, never what an upstream announcement claims: an engine with a
  Vulkan build is `any GPU` even where only one card was measured.
- A device or driver fact belongs in the component's own guide, which this table links through
  the [configuration guides](../../config/README.md). The row records only the class and the one result here.
