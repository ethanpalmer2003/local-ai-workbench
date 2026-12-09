# Strata tuning

- Default profile: [qwen4.json](qwen4.json), Qwen4-35B-A3B UD-IQ4_XS through the `strata-q4-lite` shape engine. [inkling.json](inkling.json) stays selectable with `--config`.
- Context: 131072, the `REPO_LIGHT` tier in use, and the ladder is 131072/262144/524288 as decode 69.1/71.2/64.5 with prefill 537/336/303. 1M allocates but collapses to 4.5, so 512K is the upper tier ([review](../../../notes/reviews/QWEN4-LONGCTX-2026-12-08.md)).
- Inkling expert split: `--vram-experts-gb 10.48` and `--ram-experts-gb 2.46`, carried from the working 16K profile. The 32K probe did not need a different split. Recheck VRAM before raising the context.
- Inkling speculation is off (`--draft off`). The earlier Flash Next MTP profile is retired with its pack.
- Selection mechanics and the JSON fields: [backend configuration](README.md). Launch a different file with `--config`. A loaded model keeps its settings until restart. `--context 262144` rewrites `--max-context` on the selected config and writes a materialized variant, so one JSON serves both 32K and 256K. A running backend at another size is refused rather than reused.
- Not measured: filled-context prefill, long coding tasks, and whether a larger expert cache helps at 32K. [TODO](../../../notes/TODO.md) owns the grid.
