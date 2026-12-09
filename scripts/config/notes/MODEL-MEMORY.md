# Model memory terms

One place for the names that differ between engines. Use these words the same way everywhere.

| Term | What it is | Qwen4 | DeepSeek V4.1 / Hy4 |
| --- | --- | --- | --- |
| n-gram table (generic) | A lookup table keyed by token n-grams. PLE and Engram are two implementations of this idea. | Implemented as PLE | Implemented as Engram |
| PLE, per-layer token embedding, `per_layer_token_embd` | Qwen4's n-gram table: a per-layer token lookup. This is the name to use when the engine-specific table matters. | Yes, 21.76 GB Q8_0 (about 20.3 GiB) | No |
| Engram | Strata's name for the n-gram table in DeepSeek V4.1 and Hy4. It is 110-203 GB and stays on the SSD. | No | Yes |
| n-gram speculative decoding | Draft tokens guessed from repeated n-grams in the request's own context. This is llama.cpp's `--spec-type ngram-*` family: it is a drafting feature holding a fixed in-memory table, not model storage. | On in the llama.cpp `qwen4` profile. Strata Qwen4 has MTP only | No |

## Qwen4

- Quant: on RDNA3 (gfx1101) only IQ quants are usable: K-quants decode about half the rate in
  both engines (llama.cpp 22.6 against 45.7, Strata 39.7 against 70.4 tok/s at 32K) and Q4_K_XL
  steps down above 32768. Q4_K_XL is retired here.

- llama.cpp: the `qwen4` profile loads the same Unsloth UD-IQ4_XS pack Strata runs: a 20.5 GB main shard plus the 21.76 GB Q8_0 PLE shard. The PLE shard is Unsloth's UD-Q8_K_XL shard 2, kept as the IQ4_XS split's shard 2 for both engines. It uses `--load-mode mmap --lazy-mode on -ot per_layer_token_embd=CPU --n-cpu-moe 20`. `-ot` keeps the PLE tensor on the CPU, and `--lazy-mode on` reads its rows from disk on demand. Without `--lazy-mode`, the full 20.3 GiB becomes a CPU buffer. The main shard does not fit 16 GB, so `--n-cpu-moe 20` keeps the first 20 layers' experts on the CPU, leaving about 14.9 GB of weights on the card. Without `-ot` the PLE would take 20.3 GiB of VRAM.
- Strata: Qwen4 passes shard 2 as `--ple-gguf`. `--ple-io direct` reads rows from the SSD, `mmap` maps the table, and `ram` locks it in RAM `--ple-row-cache` and `--ple-inflight` tune the reads.
- Speculation: llama.cpp `qwen4` enables `draft-mtp,ngram-mod` with MTP depth 2 and n-gram 24/48/64. Strata Qwen4 enables MTP only. Engram is a DeepSeek/Hy4 table, not a Qwen4 drafter.
- MTP has one knob. `spec-draft-n-max` is the draft depth, and the head count comes from the GGUF's `nextn` layers rather than the flag, so Qwen4's single MTP head leaves depth as the only setting. `spec-draft-n-min` and `spec-draft-p-min` are the other two levers. The n-gram values 24/48/64 are the engine's own defaults, pinned in the profile so an upstream change cannot move them silently `n_match` below 16 warns as poor quality.
- Depth 2 is a measured local pick. No Qwen or Unsloth recommendation for Qwen4 was found, and the GGUF's single `nextn` head caps what a deeper draft can buy. Measured against depth 3, generation 47.9/44.1 against 37.8/38.0 tok/s, with depth 3 accepted less (33.5% against 62.5%). Depth 2 stays.
- Depth 1 against 2 on Qwen4, two rounds: generation 40.5/45.0 against 45.8/43.7 tok/s, rewrite 44.4/44.6 against 47.7/46.1, so depth 2 is ahead on the mean of both workloads and depth 1 accepts more per draft (0.99 against 0.94 on rewrite, 0.66-0.84 against 0.57-0.62 on generation). The gap is inside this probe's spread. Depth 1 is a defensible alternative, not a win.
- The n-gram drafter is not the PLE table and is nothing like Engram in cost. llama.cpp allocates its `ngram-mod` table once per server as `4*1024*1024` entries of one token id, so about 16 MiB in RAM (see `n_match, 4*1024*1024` in `common/speculative.cpp`). It never touches the SSD, and it is not the 21.76 GB PLE tensor, which is model weights the drafter does not read.
- So a llama.cpp-versus-Strata memory comparison is not "RAM table against an SSD table". Both engines serve Qwen4's PLE from the SSD here: llama.cpp by `--lazy-mode on`, Strata by `--ple-io direct`. Neither engine drafts from a stored table either: llama.cpp drafts from context with `ngram-mod` plus the model's MTP head, and Strata drafts with MTP alone. The SSD-versus-RAM question on Qwen4 is PLE placement, and it is a per-engine flag on both sides, not a fixed difference.

Use "n-gram table" for the generic idea, and PLE or Engram when the implementation matters. Qwen4's table is PLE, not Engram. llama.cpp's `--spec-ngram-*` options are speculative decoding, not the storage table.

Measured memory modes: [Qwen4 PLE review, 2026-12-04](../../../notes/reviews/QWEN4-PLE-2026-12-04.md).
