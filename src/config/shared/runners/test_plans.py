"""Suite and probe vocabulary the test runners and the gate taxonomy share.

native suite names: model-free, native launcher/proxy, both
launcher targets the live suite can start
bounded native probes: module, arguments, seconds
"""

TEST_SUITES = ("launchers", "backends", "all")

LAUNCHER_TARGETS = ("sdcpp", "audiocpp", "llamacpp", "kobold", "practice")

BACKEND_PROBES = {
    "parakeet": ("src.tests.cases.probes.asr.parakeetcpp", [], 240),
    "practice-whisper": ("src.tests.cases.probes.asr.language_practice_whisper", [], 240),
    "practice-qwen": (
        "src.tests.cases.probes.asr.language_practice_whisper",
        ["--transcription-engine", "llamacpp-qwen-1.7b"],
        240,
    ),
    "gemma": ("src.benchmarks.speech.asr.gemma_audio_compare", ["--engines", "llamacpp", "--repeats", "1"], 300),
    "images": (
        "src.tests.cases.probes.koboldcpp.kobold_embedded_compare",
        ["--arms", "internal", "--repeats", "1"],
        300,
    ),
}
