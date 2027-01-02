# Model memory terms

One place for the names that differ between engines. Use these words the same way everywhere.

| Term | What it is |
| --- | --- |
| n-gram table (generic) | A lookup table keyed by token n-grams. PLE and Engram are two implementations. |
| PLE, per-layer token embedding, `per_layer_token_embd` | Qwen4's n-gram table: a per-layer token lookup. Use for the engine-specific table. |
| Engram | Strata's name for the n-gram table in DeepSeek V4.1 and Hy4, kept on the SSD. |
| n-gram speculative decoding | Draft tokens guessed from repeated n-grams in context. llama.cpp's `--spec-type ngram-*` family holds a fixed in-memory table, not model storage. |

## VRAM placement

- VRAM max: all GPU weights and KV. MoE every layer not on CPU.
- VRAM min: always-on weights, KV and one token's active experts. A floor, not a speed guarantee.
- CPU/disk reads cost time. KV offload is a memory-only fallback.
- Token embeddings stay in host RAM. PLE and Engram tables stay on SSD by default.

Use "n-gram table" for the generic idea, and PLE or Engram when the implementation matters. Qwen4's table is
PLE, not Engram. llama.cpp's `--spec-ngram-*` options are speculative decoding, not the storage table.
