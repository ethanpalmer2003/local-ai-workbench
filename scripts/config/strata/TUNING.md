# Strata tuning

- Default profile: the `qwen4` entry in [strata.json](strata.json), Qwen4-35B-A3B UD-IQ4_XS through the `strata-q4-lite` shape engine. The `inkling` entry stays selectable with `--config` on its generated file in state.
- Context: 131072, the `REPO_LIGHT` tier in use, and the ladder is 131072/262144/524288 as decode 69.1/71.2/64.5 with prefill 537/336/303. 1M allocates but collapses to 4.5, so 512K is the upper tier.
- Swift trial (2026-12-12): the `swift` entry serves Swift Qwen4-35B-A3B GSQ-RCO IQ3_S shard 1 (16.61 GB) through the same `strata-q4-lite` shape engine, with the shared Q8_0 PLE shard as `--ple-gguf` and an MTP runtime built from shard 1's blk.40 (`mtp-rt-blk40-swift`). Load smoke: ready in 14.2 s at 131072 and answered correctly. Decode speed and quality are unmeasured, so this stays a trial beside the `qwen4` default, not a replacement. The catalog note owns the provenance and the Unsloth-only exception.
- Inkling expert split: `--vram-experts-gb 10.48` and `--ram-experts-gb 2.46`, carried from the working 16K profile. The 32K probe did not need a different split. Recheck VRAM before raising the context.
- Inkling speculation is off (`--draft off`). The earlier Flash Next MTP profile is retired with its pack.
- Selection mechanics and the JSON fields: [backend configuration](README.md). Launch a different file with `--config`. A loaded model keeps its settings until restart. `--context 262144` rewrites `--max-context` on the selected config and writes a materialized variant, so one JSON serves both 32K and 256K. A running backend at another size is refused rather than reused.
- Not measured: filled-context prefill, long coding tasks, and whether a larger expert cache helps at 32K. [TODO](../../../notes/TODO.md) owns the grid.
