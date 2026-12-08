"""Retired llama.cpp profiles, kept as a record after their models were retired.

Nothing here is registered, imported or launched: their weights were removed on 2026-12-08, so these entries cannot
resolve a model. They stay only to name what the screens ran.
"""

MODEL = "Swift-1.5-Qwen3.8-27B-GSQ-RCO-IQ3_XXS-mtp.gguf"
INI = "swift-q3.ini"

NGRAM_BASE = {
    "ctx-size": "98304",
    "spec-type": "draft-mtp,ngram-mod",
    "spec-draft-n-max": "2",
    "spec-ngram-mod-n-min": "48",
    "spec-ngram-mod-n-max": "64",
    "spec-ngram-mod-n-match": "24",
}

PROFILES: dict[str, dict[str, object]] = {
    "swift15": {"model": MODEL, "ini": INI, "extra": NGRAM_BASE},
    "swift15-8k": {"model": MODEL, "ini": INI, "extra": {**NGRAM_BASE, "ctx-size": "8192"}},
    "swift15-ngram-legacy": {
        "model": MODEL,
        "ini": INI,
        "extra": {
            **NGRAM_BASE,
            "spec-ngram-mod-n-min": "4",
            "spec-ngram-mod-n-max": "8",
            "spec-ngram-mod-n-match": "32",
        },
    },
    "swift15-mtp-notemplate": {"model": MODEL, "ini": INI, "extra": {}},
    "swift15-mtp-medium": {"model": MODEL, "ini": INI, "extra": {"reasoning-effort": "medium"}},
    "swift15-nospec": {"model": MODEL, "ini": INI, "extra": {"spec-type": "none"}},
    "swift15-f16-kv": {"model": MODEL, "ini": INI, "extra": {"cache-type-k": "f16", "cache-type-v": "f16"}},
    "swift15-noreason": {"model": MODEL, "ini": INI, "extra": {**NGRAM_BASE, "reasoning": "off"}},
    "swift15-nofa": {
        "model": MODEL,
        "ini": INI,
        "extra": {"spec-type": "none", "fa": "off", "cache-type-k": "f16", "cache-type-v": "f16"},
    },
    "swift15-hrx": {
        "model": MODEL,
        "ini": INI,
        "extra": {
            "ctx-size": "8192",
            "cache-type-k": "f16",
            "cache-type-v": "f16",
            "spec-type": "none",
            "reasoning": "off",
        },
    },
}

# - Swift-tuned Inkling 2 Mini, retired 2026-12-08. The weights were removed on 2026-12-08.
SWIFT_INKLING_MODEL = "Swift-Inkling-2-Mini-IQ3_XXS.gguf"
SWIFT_INKLING_ISTA_MODEL = "Swift-Inkling-2-Mini-ISTA-IQ3_S.gguf"
SWIFT_INKLING_INI = "swift-inkling.ini"

PROFILES.update(
    {
        "inkling-swift-ista-iq3s": {
            "model": SWIFT_INKLING_ISTA_MODEL,
            "ini": SWIFT_INKLING_INI,
            "extra": {"ctx-size": "32768", "reasoning-effort": "max"},
        },
        "inkling-swift-iq3xxs": {
            "model": SWIFT_INKLING_MODEL,
            "ini": SWIFT_INKLING_INI,
            "extra": {"ctx-size": "32768", "reasoning-effort": "max"},
        },
    }
)
