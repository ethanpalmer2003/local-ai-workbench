# Downloads and model audit

- Models: [catalog](../config/models/__init__.py), [metadata analyzer](models/METADATA.md). Frameworks: [catalog](frameworks/framework_catalog.py), [update guide](frameworks/UPDATES.md), [manual updates](../../README.md#updates-outside-update_frameworks).
- Canonical component/path owner: `project_config.COMPONENTS`. Model destinations derive through `model_destination()`.

```text
<repo>/bat/windows/models/download_models.bat --list
<repo>/bat/windows/models/download_models.bat --group asr --list
<repo>/bat/windows/models/download_models.bat --group asr --download
<repo>/bat/windows/models/check_installed_models.bat --group asr
```

## Selection and provenance

- Default lists only. `--model` and `--group` narrow the listing or download. Without a filter, download covers every catalog entry. Resolve missing provenance before downloading unknown entries.
- Group prefixes include all children: `asr`, or `asr/whispercpp`, `asr/llamacpp`, `asr/parakeetcpp` individually.
- Existing complete targets are skipped. HF transfers use the project token/cache. Preserve credentials in `data/.env`.
- Curated non-Hub HTTPS assets require a pinned SHA256, and a Hub transfer is hashed against the catalog's recorded digest before it replaces anything. A mismatch keeps the staged file and nothing moves. Failed partials are retained.

## Transfers and upgrades

- `--range-download` uses verified authenticated ranges `--resume-file PATH` requires one model and that mode. Preserve partials until validated/retired.
- `bat/windows/models/download_models.bat` with no arguments fetches missing catalog files. It never looks for newer versions. Transfers use the Hub client, staged per model so a crashed run cannot leave a lock that blocks the next one.
- `bat/windows/models/update_models.bat` upgrades: it finds a higher version in a versioned family, downloads that file, rewrites references and moves the old weights to trash. It also refreshes files whose size no longer matches the Hub: same label and file name, re-fetched (`--dry-run` previews the plan).
- `--terminal` or `AI_VISIBLE_TERMINAL=1` on `download_models` and `update_models` opens a visible
  console window with the progress bar while the parent waits.
- `python -m scripts.download.models.updates` checks each catalog source against the Hub. A missing
  or unreachable pinned file fails. A size drift is reported. A higher version token in the same
  family is a hint. Swapping to a newer release by hand is `model_admin remove OLD --to NEW --apply --download` after the new label exists in the catalog.

## Audit and layout

- Audit compares configured/runtime/catalog paths with installed files. The review gate runs it as a blocker. Missing, unreferenced, duplicate or unavailable entries fail. Unreferenced does not mean safe to delete. Shared/app-managed weights and missing optional models require interpretation.
- `python -m scripts.download.models.download_catalog --verify` hashes every installed entry that records a digest and reports one that no longer matches it. Nothing is downloaded or moved. A bulk transfer is already checked when it lands, so this is the question a file installed earlier cannot answer. `--group`/`--model` narrow the sweep.
- LLM weights share `models/llm/{coding_models,multilingual_models,chat_models}`. avalon, loom and strata live under `models/llm/` too. Runtime/model IDs stay stable. Gemma audio projectors stay beside their main weights.
- Imagegen weights live in `data/imagegen`. videogen weights live in `data/videogen`. Strata keeps its native pack/model layout under `llm/strata`. These are declared mappings.
- `python -m scripts.download.models.quant_audit --high-only` lists installed models above 4-bit quant from GGUF metadata or safetensors dtype, excluding fixed-precision auxiliaries such as LoRAs and VAEs.

## Benchmarks

- Downloaded benchmark tools stay in `frameworks/benchmarks`. Owned runners stay in `scripts/benchmarks/`.
- Benchmark corpora: the tracked manifest in `config/benchmarks/language_corpus.json` selects each clip and its reference text, tracking upstream `main`. `python -m scripts.download.benchmarks --download` fetches those clips into `data/benchmarks/corpora`. A changed manifest hash means new numbers are a new baseline.


## Aged adoption

Nothing installs inside its entry's `cooldown_days` window. The window value is owned by the entry type:
`ToolSpec.cooldown_days` in [update_types.py](frameworks/update_types.py) for tools, `ModelDownload.cooldown_days`
in [types.py](../config/models/types.py) for models, and the period handed to `--exclude-newer` in the
`sync_python_env` bats for this repo's own environment. Tiers below name that variable, never a restated value.

| Tier | Gets it | Set where |
| --- | --- | --- |
| Default window | Every tool and model without an explicit value | The type defaults named above |
| Extended window | Niche single-vendor and ROCm/HRX-family tools: `loom/sdk`, `loom/serve`, `loom/tools`, `coding_agent/gaiacpp` | `cooldown_days` on the catalog entry |

Models carry no extended entries today. the catalog loader accepts the same field per entry.

How each kind ages: releases by publish stamp. Branch and snapshot tools land on the newest commit outside the
window. npm ages by registry publish time and PyPI wheels by upload time. The patch set and the whisper build age
by release stamp.

Models age by Hub revision: a young pin defers, and no ancestor is substituted. Vendor batch runs go against a
local mirror at the aged commit, with aged pins for their pip step. A failed aged resolution defers the whole
update. nothing installs half-aged.

Exceptions, each deliberate:


### Arbitrary CLI downloads take

- Arbitrary CLI downloads take the revision the user typed, because that path exists to fetch exactly what was named on the command line. Silently substituting an older revision would download a different artifact than the one requested.
- The toolchain self-update section and the python-upgrade scratch probe sync are not aged. The toolchain section
  updates the very binaries that perform updates. The probe syncs a throwaway copy to test a future Python, so
  ageing either would distort the job it runs.
- Non-Hub catalog URLs have no revision to age. Their recorded SHA256 pins the exact bytes instead, and a direct file URL carries no publication history to measure age against.
- One override exists for demand-now builds: `allow_fresh`, exposed as `--latest` on the build entry points and off by default everywhere. The RDNA patch `ensure()` and the whisper build respect the window unless that flag is passed, so no build path bypasses ageing silently.
- The vendor torch trio is filtered out of the ComfyUI pip step and provisioned by the vendor ROCm build, outside this updater. Letting pip install torch there would overwrite the vendor's pinned ROCm-matched build with a stock wheel.

## Quantization tools

| Framework | Tool | Here |
| --- | --- | --- |
| llama.cpp | `llama-quantize` | Installed in the Vulkan build. source trees also carry `convert_hf_to_gguf.py` |
| sd.cpp | `sd-cli -M convert --type ...` | Installed (Vulkan). converts safetensors to GGUF in one step |
| whisper.cpp | `quantize` example | Upstream source only. our build targets cli/server, so it is not installed |
| AudioCpp | none found | Ships pre-quantized GGUF. upstream has only a recipe doc |

The Nova3D Q4_K GGUF was produced with the sd.cpp convert mode from its Civitai fp16 safetensors on
2026-08-16. No conversion log was kept.

Popularity ranks: `python -m scripts.download.popularity --refresh` caches Hub downloads and likes (private
separated), GitHub stars for framework and inference-engine repos, and registry monthly downloads to
`runs/shared-state/shared/popularity.json`, then prints ranked tables with quartile bands. Raw metrics only. tiers
are assigned by hand from the ranking.

Speech checkpoint language counts/lists: [offline catalog](../config/notes/GENERATED-LANGUAGE-MATRIX.md).
