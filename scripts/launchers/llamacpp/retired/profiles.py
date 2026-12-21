"""Retired llama.cpp profiles, kept as a record after their models were retired."""

PROFILES: dict[str, dict[str, object]] = {}

PROFILES.update(
    {
        "swift-qwen4": {
            "extra": {
                "-ot": "per_layer_token_embd=CPU",
                "ctx-size": "32768",
                "lazy-mode": "on",
                "load-mode": "mmap",
                "n-cpu-moe": "20",
                "reasoning-effort": "high",
                "spec-draft-n-max": "2",
                "spec-ngram-mod-n-match": "24",
                "spec-ngram-mod-n-max": "64",
                "spec-ngram-mod-n-min": "48",
                "spec-type": "draft-mtp,ngram-mod",
            },
            "flags": ["--reasoning", "on"],
            "ini": "qwen4.ini",
            "model": "llamacpp/Swift-Qwen4-35B-A3B-GSQ-RCO-IQ3_S",
        }
    }
)
