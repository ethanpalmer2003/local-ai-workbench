# New models

Where to look for new models, by catalog category. Tracked families and their current local
models stay in the [model families table](README.md#model-families-to-track). Nothing here
installs anything: a candidate still goes through `model_admin add`, the aged-adoption
cooldown, and a trial measurement before it replaces a default.

## Look here first

Hugging Face hub sorts are the fast pass for every category: sort by downloads, then scan the
trending list. Vendor and engine release pages tell you the release is real and current.
Local signals come from our own tooling before any download.

| Category | Look here | Signal to act on |
| --- | --- | --- |
| `llm-coding` | Hub text-generation by downloads. Tracked-family releases from the families table | A newer release of a tracked family, or a new family that screens well |
| `llm-multilingual` | Hub text-generation by downloads, filtered to multilingual models. Gemma and Qwen release notes | A tracked family ships a multilingual refresh |
| `llm-chat` | Hub text-generation by downloads | A chat-tuned release of a tracked family |
| `llm-projector` | The base model's own release page | A new projector pairing for a tracked model |
| `asr` | Hub automatic-speech-recognition by downloads. NeMo, Parakeet, Moonshine and Whisper upstream releases | A new checkpoint family, or a major revision of an installed one |
| `tts` | Hub text-to-speech by downloads. Engine upstreams such as Kokoro, F5-TTS and Chatterbox releases | A new voice engine release our engines can load |
| `tts-multilingual` | Hub text-to-speech by downloads, filtered to multilingual models | A multilingual release in a tracked engine |
| `image` | Hub diffusers and text-to-image by downloads. Civitai trending. Vendor releases (Flux, Qwen-Image, Z-Image) | A new base model with local workflow support |
| `videogen` | Hub diffusers and text-to-video by downloads. LTX, Wan, HunyuanVideo and MiniMax releases | A new video base model we can run locally |
| `embedding` | Hub sentence-similarity by downloads | A successor to the installed embedder |

## Local signals first

- `python -m scripts.download.popularity --refresh` refetches Hub downloads and likes for the
  whole inventory. `--oldest` lists by stalest last-updated instead of rank.
- `python -m scripts.download.models.update_models --dry-run` and
  `python -m scripts.download.models.updates --only "<label>"` report when a tracked model's
  `main` revision moved. The answer is to take the new release, per the catalog policy in
  the [model catalog](README.md).
- A candidate that looks worth screening goes in with `model_admin add --overlay`, gets a
  trial measurement, and only then replaces anything. Downloads respect each entry's
  `cooldown_days` aged-adoption window.

## Families under watch

Standing watch list, screened when a release lands: Gemma, Mistral, Qwen, Inkling and Muse
Glimmer. Current local models and per-family status stay in the
[families table](README.md#model-families-to-track). This page only states where to look.
