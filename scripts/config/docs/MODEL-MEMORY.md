# Model memory terms

One place for the names that differ between engines. Use these words the same way everywhere.

| Term | What it is | Qwen4 | DeepSeek V4.1 / Hy4 |
| --- | --- | --- | --- |
| n-gram table (generic) | A lookup table keyed by token n-grams. PLE and Engram are two implementations. | Implemented as PLE | Implemented as Engram |
| PLE, per-layer token embedding, `per_layer_token_embd` | Qwen4's n-gram table: a per-layer token lookup. Use for the engine-specific table. | Yes: 21.76 GB Q8_0 | No |
| Engram | Strata's name for the n-gram table in DeepSeek V4.1 and Hy4. 110-203 GB, kept on the SSD. | No | Yes |
| n-gram speculative decoding | Draft tokens guessed from repeated n-grams in context. llama.cpp's `--spec-type ngram-*` family holds a fixed in-memory table, not model storage. | On in llama.cpp `qwen4`. Strata Qwen4: MTP only | No |

## VRAM placement

- VRAM max: all GPU weights and KV. MoE every layer not on CPU.
- VRAM min: always-on weights, KV and one token's active experts. a floor, not a speed guarantee.
- CPU/disk reads cost time. KV offload is a memory-only fallback.
- Token embeddings stay in host RAM. PLE and Engram tables stay on SSD by default.

### Glimmer tests show it

- Glimmer tests show it roughly halves decode ([tuning](../llamacpp/TUNING.md)).

## Qwen4

- Quant: in the 2026-12-08 gfx1101 screen, K-quants decoded about half as fast as IQ quants
  (llama.cpp 22.6 vs 45.7, Strata 39.7 vs 70.4 tok/s at 32K). Treat that as dated, likely upstream.
  recheck newer builds. A
  [report](https://www.reddit.com/r/LocalLLM/comments/1ykh1m9/radiance_rdna3_support/) on Radiance
  2.9.0 RDNA3 says GGUF K-quants fall back to CPU, with rad-convert first.
- Gemma favors Q4_0 over IQ4_XS ([comparisons](../../benchmarks/MODEL-COMPARISONS.md)). IQ/K direction is
  model specific.
- Q4_K_XL was passed over.

- llama.cpp: `qwen4` loads Unsloth UD-IQ4_XS:
  - Shards: 20.5 GB main plus the 21.76 GB Q8_0 PLE shard from UD-Q8_K_XL, reused by every Qwen4
    quant and both engines.
  - Flags: `--load-mode mmap --lazy-mode on -ot per_layer_token_embd=CPU --n-cpu-moe 20`.
  - `-ot` keeps PLE on CPU. Lazy mode reads rows from disk on demand (without it, 20.3 GiB becomes
    a CPU buffer). 20 expert layers stay on CPU.
  - The [memory planner](../../tools/reporting/model_memory.py) estimates 14.09 GB (13.12 GiB) of
    VRAM and 9.35 GB (8.71 GiB) of host RAM at 128K.

### Estimate plus the 2.23

  - Estimate plus the 2.23 GiB MoE cache from the 32K `--moe-cache-fit` probe gives 15.35 GiB
    against the measured 15.29 GiB. The flag stays off because decode fell to 7.6 tok/s.
- Strata: passes shard 2 as `--ple-gguf`. `--ple-io direct` reads rows from SSD, `mmap` maps the
  table, and `ram` locks it in RAM. `--ple-row-cache` and `--ple-inflight` tune the reads.
- Speculation: llama.cpp `qwen4` enables `draft-mtp,ngram-mod` with MTP depth 2 and n-gram
  24/48/64. Strata Qwen4 enables MTP only. Engram is a DeepSeek/Hy4 table, not a Qwen4 drafter.
- MTP has one knob. `spec-draft-n-max` is the draft depth, and the head count comes from the
  GGUF's `nextn` layers rather than the flag, so Qwen4's single MTP head leaves depth as the only
  setting. `spec-draft-n-min` and `spec-draft-p-min` are the other two levers. The n-gram values
  24/48/64 are the engine's own defaults, pinned in the profile. `n_match` below 16 warns as poor
  quality.
- Depth 2 is a measured local pick. No Qwen or Unsloth recommendation for Qwen4 was found, and
  the GGUF's single `nextn` head caps what a deeper draft can buy. Measured against depth 3,
  generation 47.9/44.1 against 37.8/38.0 tok/s, with depth 3 accepted less (33.5% against
  62.5%). Depth 2 stays.

### Depth 1 against 2, two rounds

- Depth 1 against 2, two rounds: generation 40.5/45.0 against 45.8/43.7 tok/s and rewrite
  44.4/44.6 against 47.7/46.1. Depth 2 leads the mean. Depth 1 accepts more per draft (0.99
  against 0.94 on rewrite, 0.66-0.84 against 0.57-0.62 on generation), inside this probe's spread.
- The n-gram drafter is not the PLE table and is nothing like Engram in cost. llama.cpp allocates
  its `ngram-mod` table once per server as `4*1024*1024` entries of one token id, about 16 MiB
  in RAM. It never touches SSD and is not the 21.76 GB PLE tensor.
- Both engines read Qwen4's PLE from SSD (llama.cpp lazy mode, Strata `--ple-io direct`) and
  neither drafts from a stored table: llama.cpp uses context `ngram-mod` plus MTP, Strata MTP
  only. This is PLE placement, not RAM-versus-SSD storage.

Use "n-gram table" for the generic idea, and PLE or Engram when the implementation matters. Qwen4's table is
PLE, not Engram. llama.cpp's `--spec-ngram-*` options are speculative decoding, not the storage table.
