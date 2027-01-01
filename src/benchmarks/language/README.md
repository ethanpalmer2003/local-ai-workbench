# Language practice benchmarks

- `framework_compare`: the practice stack (chat, speech, recognition) against Lemonade on the language corpus, one stack at a time. Entry: `scripts/windows/benchmarks/benchmark_framework_compare.bat`.
- `framework_compare_serving`: starting, probing and stopping each stack.
- `language_corpus`: the multilingual corpus a language run speaks and hears, its speech-rate bands and its provenance identity. The manifest is owned by [language_corpus.json](../../config/benchmarks/language_corpus.json).

Shared measurement rules: [benchmark guide](../README.md). New results go under `data/benchmarks/language/`.
