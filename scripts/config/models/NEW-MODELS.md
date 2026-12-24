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
