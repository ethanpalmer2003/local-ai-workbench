# New models

Where to look for new models, by catalog category. Current local families live in the
[model catalog](catalog.json). Parameter splits live in [future_models.yaml](future_models.yaml),
shown in [GENERATED-FUTURE-MODELS.md](GENERATED-FUTURE-MODELS.md), and render as a table with
`python -m src.tools.reporting.model_memory --future`.
Nothing here installs anything: candidates still pass `model_admin add`, aged adoption, and a trial
before replacing a default.

## Primary sources: leaderboards

Rank on the category's main community leaderboard is the primary signal: Hugging Face benchmark
spaces plus Artificial Analysis, open weights only.

| Category | Primary sources |
| --- | --- |
| `llm-coding` | [Artificial Analysis models](https://artificialanalysis.ai/leaderboards/models?weights=open), filtered to small local sizes. [OpenEvals local LLM leaderboard](https://huggingface.co/spaces/OpenEvals/local-llm-leaderboard) |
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

A high benchmark score alone is not enough. Require sustained Hugging Face downloads and likes beside
the high score before screening a candidate.

- `python -m src.download.popularity --refresh` refetches Hub downloads and likes for the whole inventory.
  `--fill` retries only empty or errored rows.
- `python -m src.download.models.update_models --dry-run` and
  `python -m src.download.models.updates --only "<label>"` report when a tracked model's `main` revision moved.
- A candidate that passes both signals goes in with `model_admin add --overlay`, gets a trial measurement,
  and only then replaces anything. Downloads respect each entry's `cooldown_days` aged-adoption window.

## Closed-weight models

Watch for open-weight releases. Qwen previously released open-weight audio models such as Qwen3-ASR,
but Qwen-Audio-4 and these image releases are closed-weight, with Qwen-Audio-4 API-only, so nothing is
downloadable now.

| Model | Access | Watch | Notes |
| --- | --- | --- | --- |
| Qwen Image 3.0 | Closed weights | Open-weight release | Image model |
| Qwen Image 3.5 | Closed weights | Open-weight release | Image model |
| `qwen-audio-4-live` | API-only, closed weights | Open-weight release | Native full-duplex. hands harder tasks to a background reasoning model. standby mode halves the idle rate |
| `qwen-audio-4-asr` | API-only, closed weights | Open-weight release | 153 languages. speaker labels and visual context |
| `qwen-audio-4-tts` | API-only, closed weights | Open-weight release | 138 languages and 24 dialects. separate voice and style control |

Qwen-Audio-4 was released on December 30, 2026 as three API-only models: `qwen-audio-4-live`,
`qwen-audio-4-asr` and `qwen-audio-4-tts`.

