"""One removed feature per case: the exact blocks to take out, the spec, the probe and the tests."""

from dataclasses import dataclass


@dataclass(frozen=True)
class FeatureCase:
    """A feature a sandbox can remove, probe and grade without a model in the loop."""

    name: str
    summary: str
    spec: str
    code_path: str
    code_old: str
    test_path: str
    test_old: str
    check: str
    test_paths: tuple[str, ...]


SPEECH_RATE_CODE = """# Characters per second a real speaker produces. The manifest may tune it per corpus
DEFAULT_SPEECH_RATE = {"latin": (9.0, 28.0), "cjk": (2.5, 14.0)}


def speech_rate() -> dict[str, tuple[float, float]]:
    \"\"\"Rate bands a synthesized sentence must fall inside to count as speech.\"\"\"
    recorded = fleurs.spec().get("speech_rate") or {}
    bands = dict(DEFAULT_SPEECH_RATE)
    for script, values in recorded.items():
        if script in bands and isinstance(values, list) and len(values) == 2:
            bands[script] = (float(values[0]), float(values[1]))
    return bands"""

SPEECH_RATE_TEST = """    def test_the_manifest_states_the_speaking_rate_each_script_must_fall_inside(self):
        bands = language_corpus.speech_rate()
        self.assertEqual(set(bands), {"latin", "cjk"})
        self.assertLess(bands["latin"][0], bands["latin"][1])
        self.assertLess(bands["cjk"][0], bands["cjk"][1])"""

SPEECH_RATE_CHECK = """
from unittest.mock import patch

from scripts.benchmarks.language import language_corpus
from scripts.download import benchmarks as fleurs


def bands_for(spec):
    with patch.object(fleurs, "spec", return_value=spec):
        return language_corpus.speech_rate()


assert bands_for({}) == {"latin": (9.0, 28.0), "cjk": (2.5, 14.0)}
assert bands_for({"clips": []}) == {"latin": (9.0, 28.0), "cjk": (2.5, 14.0)}
tuned = bands_for({"speech_rate": {"latin": [4, 18], "cjk": ["3.5", 9]}})
assert tuned == {"latin": (4.0, 18.0), "cjk": (3.5, 9.0)}, tuned
assert bands_for({"speech_rate": {"latin": "bad", "cjk": [1, 2, 3], "xx": [1, 2]}}) == {
    "latin": (9.0, 28.0),
    "cjk": (2.5, 14.0),
}
first = bands_for({})
first["latin"] = (0.0, 0.0)
assert bands_for({})["latin"] == (9.0, 28.0), "mutating a returned band changed the defaults"
print("all checks passed")
"""

SPEECH_RATE_SPEC = """Implement the `speech_rate` feature in `scripts/benchmarks/language/language_corpus.py`.

The module already loads the pinned corpus manifest through `fleurs.spec()` (from
`scripts.download.benchmarks`). Add a `speech_rate()` function there returning the characters-per-second
bands a synthesized sentence must fall inside to count as speech, as a dict with exactly two keys:

- `latin`: default `(9.0, 28.0)`
- `cjk`: default `(2.5, 14.0)`

The manifest may tune a corpus: its optional `speech_rate` mapping names a script (`latin` or `cjk`) and a
two-item list `[low, high]`. Apply a tuning only when the script is one of the two keys and the value is a
list of exactly two items; convert both items with `float()`. Ignore every other entry (unknown scripts,
non-list values, lists of any other length). A missing or empty `speech_rate` mapping changes nothing.
Each call returns a fresh dict, so mutating a returned band never changes later calls.

Callers read `bands["latin"]` and `bands["cjk"]` as `(low, high)` pairs, for example in
`scripts/benchmarks/language/framework_compare.py`."""

CASES = {
    "speech-rate": FeatureCase(
        name="speech-rate",
        summary="language_corpus.speech_rate() and its manifest-tuned speaking-rate bands.",
        spec=SPEECH_RATE_SPEC,
        code_path="scripts/benchmarks/language/language_corpus.py",
        code_old=SPEECH_RATE_CODE,
        test_path="scripts/tests/cases/shared/benchmarks/test_language_corpus.py",
        test_old=SPEECH_RATE_TEST,
        check=SPEECH_RATE_CHECK,
        test_paths=("scripts/tests/cases/shared/benchmarks/test_language_corpus.py",),
    )
}

MODES = ("code-only", "tests-removed")
