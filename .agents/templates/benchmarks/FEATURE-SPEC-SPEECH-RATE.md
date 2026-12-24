# Speech rate feature

Implement the `speech_rate` feature in `scripts/benchmarks/language/language_corpus.py`.

The module already loads the pinned corpus manifest through `fleurs.spec()` (from
`scripts.download.benchmarks`). Add a `speech_rate()` function there returning the characters-per-second
bands a synthesized sentence must fall inside to count as speech, as a dict with exactly two keys:

- `latin`: default `(9.0, 28.0)`
- `cjk`: default `(2.5, 14.0)`

- The manifest may tune a corpus: its optional `speech_rate` mapping names a script (`latin` or
  `cjk`) and a two-item list `[low, high]`.
- Apply a tuning only when the script is one of the two keys and the value is a list of exactly two
  items.
- Convert both items with `float()`.
- Ignore every other entry (unknown scripts, non-list values, lists of any other length).
- A missing or empty `speech_rate` mapping changes nothing.

## Each call returns a

- Each call returns a fresh dict, so mutating a returned band never changes later calls.

Callers read `bands["latin"]` and `bands["cjk"]` as `(low, high)` pairs, for example in
`scripts/benchmarks/language/framework_compare.py`.
