# New models

Where to look for new models, by catalog category. Tracked families and their current local
models stay in the [model families table](README.md#model-families-to-track). Nothing here
installs anything: a candidate still goes through `model_admin add`, the aged-adoption
cooldown, and a trial measurement before it replaces a default.

## Primary sources: leaderboards

The primary signal is rank on the main community leaderboard for the category: the popular
Hugging Face benchmark space where one exists, plus Artificial Analysis. Only open-weight
models matter here, so apply the open-weights filter on Artificial Analysis wherever it
exists.

| Category | Primary sources |
| --- | --- |
| `llm-coding` | [Artificial Analysis models](https://artificialanalysis.ai/leaderboards/models?weights=open), filtered to small local sizes. [OpenEvals local LLM leaderboard](https://huggingface.co/spaces/OpenEvals/local-llm-leaderboard) (new, but built for local setups) |
| `llm-multilingual` | [Artificial Analysis multilingual models](https://artificialanalysis.ai/models/multilingual), open weights. Underlying benchmark: Global-MMLU and Global-MMLU-Lite |
| `llm-chat` | [Artificial Analysis models](https://artificialanalysis.ai/leaderboards/models?weights=open), open weights |
| `llm-projector` | The base model's own leaderboard row. Projectors follow their base release |
| `asr` | [HF open ASR leaderboard](https://huggingface.co/spaces/hf-audio/open_asr_leaderboard). [Artificial Analysis non-streaming](https://artificialanalysis.ai/speech-to-text/non-streaming) and [streaming](https://artificialanalysis.ai/speech-to-text/streaming), open weights |
| `tts` | [HF open TTS leaderboard](https://huggingface.co/spaces/hf-audio/open_tts_leaderboard). [Artificial Analysis controlled voice](https://artificialanalysis.ai/text-to-speech/leaderboard/controlled-voice?open-weights=true) and [provider voice](https://artificialanalysis.ai/text-to-speech/leaderboard/provider-voice?open-weights=true&category=entertainment), open weights |
| `tts-multilingual` | The TTS boards above, multilingual models only |
| `image` | [Artificial Analysis text-to-image](https://artificialanalysis.ai/image/leaderboard/text-to-image?open-weights=true), open weights |
| `videogen` | [HF video generation arena](https://huggingface.co/spaces/ArtificialAnalysis/Video-Generation-Arena-Leaderboard) |
| `embedding` | [HF MTEB leaderboard](https://huggingface.co/spaces/mteb/leaderboard). Low investment currently |

## Multilingual LLM options

MMMLU is the working indication of multilingual ability. Scores below are Google's Gemma 4
card figures. The current practice default, Gemma 4 E4B, is a placeholder until a mid-tier
pick replaces it. Every option fits 16 GB VRAM and 32 GB RAM at the listed quant.

| Option | MMMLU | Size here | Note |
| --- | --- | --- | --- |
| Gemma 4 E4B IQ4_XS | 76.6% | 4.7 GB installed | Current practice default. Placeholder |
| Gemma 4 12B IQ4_XS | 83.4% | 6.7 GB class (a 12B finetune is the installed chat default) | Mid-tier step up |
| Gemma 4 26B A4B IQ2/IQ3 | 86.3% | MoE, 4B active. fits with offload | Best score per active parameter |
| Gemma 4 31B IQ2 | 88.4% | Dense. tight KV in 16 GB | Highest score, least headroom |
| Qwen4-35B-A3B IQ4_XS | Not published as text | Coding default, MoE offload | Check on the AA multilingual board instead |

## Secondary validation: downloads

A high benchmark score alone is not enough. Some models are benchmaxxed: tuned for one
leaderboard with thin real use. Require sustained Hugging Face downloads and likes beside
the high score before screening a candidate.

- `python -m scripts.download.popularity --refresh` refetches Hub downloads and likes for
  the whole inventory. `--oldest` lists by stalest last-updated instead of rank.
- `python -m scripts.download.models.update_models --dry-run` and
  `python -m scripts.download.models.updates --only "<label>"` report when a tracked model's
  `main` revision moved. The answer is to take the new release, per the catalog policy in
  the [model catalog](README.md).
- A candidate that passes both signals goes in with `model_admin add --overlay`, gets a
  trial measurement, and only then replaces anything. Downloads respect each entry's
  `cooldown_days` aged-adoption window.

## Families under watch

Standing watch list, screened when a release lands: Gemma, Mistral, Qwen, Inkling and Muse
Glimmer. Current local models and per-family status stay in the
[families table](README.md#model-families-to-track). This page only states where to look.
