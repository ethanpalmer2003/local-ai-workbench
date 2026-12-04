# Strata tuning

- Default profile: [inkling.json](inkling.json), the Unsloth Inkling 2 Mini IQ3_XXS GGUF loaded in place with the `strata-inkling` shape engine.
- Context: 32768. A 2026-12-04 load-and-answer probe started the engine, listed the model at 32768 and returned a chat completion without paging; the short 8-token reply decoded at 48.2 tok/s with a 20-token prompt at 67.1 tok/s. Long-task decode, cold prefill and sustained context are still unmeasured, so this is a fit check rather than a ranking.
- Expert split: `--vram-experts-gb 10.48` and `--ram-experts-gb 2.46`, carried from the working 16K profile. The 32K probe did not need a different split; recheck VRAM before raising the context.
- Speculation is off (`--draft off`); the earlier Flash Next MTP profile is retired with its pack.
- Selection mechanics and the JSON fields: [backend configuration](README.md). Launch a different file with `--config`; a loaded model keeps its settings until restart. `--context 65536` rewrites `--max-context` on the selected config and writes a materialized variant, so one JSON serves both 32K and 64K; a running backend at another size is refused rather than reused.
- Not measured: filled-context prefill, long coding tasks, and whether a larger expert cache helps at 32K. [TODO](../../../notes/TODO.md) owns the grid.
