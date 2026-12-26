# Strata tuning

- Default profile: the `qwen4` entry in [strata.json](strata.json), Qwen4-35B-A3B UD-IQ4_XS through the `strata-q4-lite` shape engine. Repo rules still hold: 131072 context tier and int8 KV. The profile also pins `--prefill 4096` and `--vram-reserve-mib 1024`, tracked values rather than engine defaults. On this 31 GiB host the 4096 chunk leaves most prompt-lend experts in files. The [PolyStrata comparison](../../benchmarks/MODEL-COMPARISONS.md#qwen4-polystrata-against-strata-on-the-rx-7800-xt) records the effect.
- Context: 131072, the `REPO_LIGHT` tier in use, and the ladder is 131072/262144/524288 as decode 69.1/71.2/64.5 with prefill 537/336/303. 1M allocates but collapses to 4.5, so 512K is the upper tier.
- First coding screen 2026-12-12: Pi on Strata, Aider polyglot (5 tasks, 1 repeat, 32K). UD-IQ4_XS
  solved 4/5 with median decode 96.4 tok/s and median task time 16.9 s (run `1797097433082220900`
  under `data/benchmarks/coding_agent/`). One repeat per task is a screen, not a quality ranking.
- Selection mechanics and the JSON fields: [backend configuration](README.md). Launch a different file with `--config`. A running model keeps its settings until the next restart. `--context 262144` rewrites `--max-context` on the selected config and writes a materialized variant, so one JSON serves both 128K and 256K. A running backend at another size is refused rather than reused.
- Not measured: filled-context prefill, long coding tasks, and whether a larger expert cache helps at 32K. [TODO](../../../notes/TODO.md) covers the grid.
