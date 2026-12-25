# Benchmark corpus manifest

`language_corpus.json` describes the clips a language run speaks and hears: the corpus, the
split, and each selected clip's archive member and reference text.

- The manifest follows upstream `main` rather than a fixed revision. The fetcher extracts only the listed members: `python -m scripts.download.benchmarks --download`.
- `manifest_sha256` is this file's own digest, recorded in run provenance. Editing any clip marks an earlier run's corpus stale instead of silently mixing audio.
- The selection rule and clip count are the file's own `selection` and `clips` fields. Reader: [benchmarks.py](../../download/benchmarks.py). Run side: [language_corpus.py](../../benchmarks/language/language_corpus.py).
