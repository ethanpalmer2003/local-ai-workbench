# Future models to watch

Current reference checkpoint for each tracked family and midrange candidate, with its parameter split in
billions. Main counts non-n-gram parameters loaded in RAM and VRAM. N-gram is a separate table. Future
numbered releases are expected near the same split until a model card says otherwise.

Estimates come from `python -m scripts.tools.reporting.model_memory --future` using
`scripts/config/models/future_models.json` and the shared memory estimator.

KV is the q8_0 cache at 128K from full, sliding-window, MLA, indexer and recurrent state, with q8_0 at
1.0625 bytes per element. The Qwen4 row matches the saved 32K server log scaled to 128K: 1.85 GB including
the indexer and recurrent state.

Quant for 48 GB is the largest GGUF quant whose main weights and KV fit after 4 GB RAM and 1 GB VRAM
reservations (41.93 GB usable). It is the max-resident choice and a static estimate. PLE and Engram
side tables are excluded from the budget and stay on SSD by default.

SSD expert offload can run larger quants at slower decode. Only NemoChonk Nano has a queued trial. The
other midrange rows are context only, not planned tests.

| Expected release | Reference checkpoint | Main | Active | Non-active | N-gram | KV 128K Q8 | Quant for 48 GB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Gemma next 12B | Gemma 4 12B | 12B | 12B | 0 | 0 | 1.32 GB | Q8_0 |
| Gemma next 26B A4B | Gemma 4 26B A4B | 26B | 4B | 22B | 0 | 1.54 GB | Q8_0 |
| Gemma next 31B | Gemma 4 31B | 31B | 31B | 0 | 0 | 6.15 GB | Q8_0 |
| Qwen next A3B | Qwen4-35B-A3B | 35B | 3.8B | 31.2B | 20.5B | 1.85 GB | Q8_0 |
| Qwen next 27B | Qwen3.8 27B | 27.8B | 27.8B | 0 | 0 | 4.56 GB | Q8_0 |
| Muse Glimmer next | Muse Glimmer 1.5 30B | 29.6B | 29.6B | 0 | 0 | 0.97 GB | Q8_0 |
| Ling-3.3 Air | Ling-3.2 Air | 124B | 5.5B | 118.5B | 0 | 0.56 GB | Q2_K |
| Qwen4 Flash/Lite/Air | Qwen3.8-Flash-Next | 125B | 6B | 119B | 51B | 2.14 GB | IQ2_XS |
| NemoChonk Nano / Mistral 5 Nano | NemoChonk Nano 95B-A7B Preview | 95.2B | 6.7B | 88.5B | 0 | 0.57 GB | IQ3_XXS |

- Gemma 4 E4B uses effective-parameter naming: 4.5B effective, 8B with embeddings.
- Muse Glimmer 1.5 30B is 29.6B total including its ~1.8B vision encoder, with a 27.9B text decoder.
- The Qwen4 Flash/Lite/Air name and size are not confirmed. Qwen3.8-Flash-Next also carries a 4B MTP head in some totals.
- Ling-3.3 Air is expected, not released.
- NemoChonk Nano is the preview name for Mistral 5 Nano.

## Upcoming video models

Video memory depends on resolution and clip length, so these stay outside the KV-cache estimator.

| Expected release | Model | Reference | Status |
| --- | --- | --- | --- |
| Not announced | FLUX 3 Dev | FLUX 3 Video | Announced in the [FLUX 3 launch plan](https://bfl.ai/blog/flux-3) as open-weight access to the multimodal backbone for video, audio, image and action prediction. No weights or public repository as of 2026-12-25. |

## Closed-weight image models

Watch for open-weight releases. nothing is downloadable now.

| Model | Access | Watch |
| --- | --- | --- |
| Qwen Image 3.0 | Closed weights | Open-weight release |
| Qwen Image 3.5 | Closed weights | Open-weight release |
