# New models

Where to look for new models, by catalog category. Current local families stay in the
[model families table](README.md#model-families-to-track). parameter splits stay in
[future models](FUTURE-MODELS.md). Nothing here installs anything: candidates still pass
`model_admin add`, aged adoption, and a trial before replacing a default.

## Primary sources: leaderboards

Rank on the category's main community leaderboard is the primary signal: Hugging Face
benchmark spaces plus Artificial Analysis, open weights only.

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
card figures. Active selections live in the [defaults map](../README.md#defaults-and-overlay). Every option fits
16 GB VRAM and 32 GB RAM at the listed quant.

| Option | MMMLU | Size here | Note |
| --- | --- | --- | --- |
| Gemma 4 E4B IQ4_XS | 76.6% | 4.7 GB installed | Placeholder baseline |
| Gemma 4 12B IQ4_XS | 83.4% | 6.7 GB class | Mid-tier step up |
| Gemma 4 26B A4B IQ2/IQ3 | 86.3% | MoE, 4B active. fits with offload | Best score per active parameter |
| Gemma 4 31B IQ2 | 88.4% | Dense. tight KV in 16 GB | Highest score, least headroom |
| Qwen4-35B-A3B IQ4_XS | Not published as text | MoE offload | Check on the AA multilingual board instead |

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

## Omni models

Native any-to-any models to screen later. None installed.

| Candidate | Shape | Capabilities | Runtime | Status |
| --- | --- | --- | --- | --- |
| [MiniCPM-o 5.5](https://huggingface.co/openbmb/MiniCPM-o-5_5) | 35B-A3B MoE, Apache-2.0 | Full-duplex audio/video, speech, tools | GGUF/int4. llama.cpp, llama.cpp-omni | Watch |

## Speech-to-speech candidates

- [Fish Audio Realtime1-Mini-Thinker](https://huggingface.co/fishaudio/realtime1-mini-thinker) is a
  35B-A3B speech-in, text-out reasoning model. Paired with
  [Realtime1-Mini-ATD](https://huggingface.co/fishaudio/realtime1-mini-atd) turn detection and a
  streaming TTS model such as Fish Audio Drama 3, it forms an S2S voice-agent loop. The Thinker card
  lists `en` and `zh`. ATD lists ten languages. The multilingual trial is in
  [TODO](../../../notes/TODO.md).

## Families under watch

Standing watch list, screened when a release lands: Gemma, Mistral, Qwen, Inkling and Muse
Glimmer. Current local models and per-family status stay in the
[families table](README.md#model-families-to-track). This page only states where to look.

## Local heavier MoE candidates

Midrange between Qwen4-35B-A3B (Artificial Analysis Intelligence Index about 25) and DeepSeek
V4.1 Flash (about 40) on a 32 GB RAM, 16 GB VRAM box:

- [NemoChonk Nano / Mistral 5 Nano Preview](https://huggingface.co/mistralai/NemoChonk-Nano-95B-A7B-Preview) (95B total, 6.7B active): index about 34 to 36, the closest midrange quality. Preview only: no Strata family and no `nemochonk` architecture in current llama.cpp. The smallest [ISTA GSQ-RCO](https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF) and [Unsloth](https://huggingface.co/unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF) GGUFs are 26.5 to 26.8 GB, so only a small quant with expert offload fits the box. Mistral 5 models have provably dead weights (Nano and Flash); a [pruning report](https://www.reddit.com/r/LocalLLM/comments/1yvzkcl/chonk_got_smaller/) removed 10 GB from an EXL3 2.75 bpw Flash quant, freeing 10 GB of VRAM for KV cache or more MoE experts. A pruned preview GGUF is at [JackAgentLead/NemoChonk-Diet-95B-A7B-K384-GGUF](https://huggingface.co/JackAgentLead/NemoChonk-Diet-95B-A7B-K384-GGUF); recheck pruning for the non-preview release. [TODO](../../../notes/TODO.md) tracks the trial.
- [Qwen3.8-Flash-Next](https://huggingface.co/Qwen/Qwen3.8-Flash-Next) (125B total, 6B active): runnable through Strata now. Its Coder family needs about 32 GB RAM and a 58.4 GB download, or Gyro-S needs 27.6 GB of VRAM and RAM together with a 58.5 GB download. Index about 28, above Qwen4 and below NemoChonk.
- [Ling-3.2-Air](https://huggingface.co/inclusionAI/Ling-3.2-air) (124B total, 5.5B active): Strata family, 86.8 GB model file, index about 23, reading experts from the SSD at tier C on 32 GB RAM. Tencent Hy4-Flash (220B total, 12B active) is heavier still with an index about 22.
