from dataclasses import dataclass, field, replace
from enum import StrEnum

from scripts.config import models as model_cfg


class ContextSize(StrEnum):
    K16 = "16384"
    K32 = "32768"
    K48 = "49152"
    K64 = "65536"
    K80 = "81920"
    K96 = "98304"
    K128 = "131072"
    K160 = "163840"
    K192 = "196608"
    K200 = "204800"
    K256 = "262144"


@dataclass
class LLMProfile:
    model: str
    ini: str
    extra_args: dict[str, str] = field(default_factory=dict)


def with_extra(base: LLMProfile, **extra: str) -> LLMProfile:
    return replace(base, extra_args={**base.extra_args, **extra})


def model_base(model: str, ini: str) -> LLMProfile:
    return LLMProfile(model=model, ini=ini)


# --- common bases ------------------------------------------------------

BASE: dict[str, str] = {"ctx-size": ContextSize.K96}

NGRAM_BASE = {
    **BASE,
    "spec-type": "draft-mtp,ngram-mod",
    "spec-draft-n-max": "2",
    "spec-ngram-mod-n-min": "48",
    "spec-ngram-mod-n-max": "64",
    "spec-ngram-mod-n-match": "24",
}


# --- Swift 1.5 ---------------------------------------------------------

SWIFT15_BASE = model_base(model_cfg.path("llamacpp/Swift-1.5-Qwen3.8-27B-GSQ-RCO-IQ3_XXS-mtp").name, "swift-q3.ini")

SWIFT15_MTP_NGRAM = with_extra(SWIFT15_BASE, **NGRAM_BASE)
SWIFT15_MTP_NGRAM_8K = with_extra(SWIFT15_MTP_NGRAM, **{"ctx-size": "8192"})
SWIFT15_MTP_NGRAM_LEGACY = with_extra(
    SWIFT15_MTP_NGRAM, **{"spec-ngram-mod-n-min": "4", "spec-ngram-mod-n-max": "8", "spec-ngram-mod-n-match": "32"}
)
SWIFT15_MTP_NOTEMPLATE = SWIFT15_BASE
SWIFT15_MTP_MEDIUM = with_extra(SWIFT15_BASE, **{"reasoning-effort": "medium"})
SWIFT15_NOSPEC = with_extra(SWIFT15_BASE, **{"spec-type": "none"})
# - KV precision screen: same flags as the default profile, f16 cache instead of q8'
SWIFT15_F16_KV = with_extra(SWIFT15_BASE, **{"cache-type-k": "f16", "cache-type-v": "f16"})
# - reasoning-off screen: does the think block swallow the answer at depth
SWIFT15_NOREASON = with_extra(SWIFT15_MTP_NGRAM, **{"reasoning": "off"})
# - diagnostic pair for the flash-attention question: attention off needs f16 KV, so it states both
SWIFT15_NOFA = with_extra(
    SWIFT15_BASE, **{"spec-type": "none", "fa": "off", "cache-type-k": "f16", "cache-type-v": "f16"}
)
SWIFT15_HRX = with_extra(
    SWIFT15_BASE,
    **{"ctx-size": "8192", "cache-type-k": "f16", "cache-type-v": "f16", "spec-type": "none", "reasoning": "off"},
)


# --- Inkling 2 Mini ----------------------------------------------------
# - looped MoE: no MTP or ngram speculation, and Unsloth's guide asks for temperature 1.0, top-p 1.0,
#   top-k 0 and min-p 0.0, which the INI carries as the server default
INKLING_BASE = model_base(model_cfg.path("llamacpp/unsloth_Inkling-2-Mini-UD-IQ3_XXS").name, "inkling-q3.ini")
INKLING_32K = with_extra(INKLING_BASE, **{"ctx-size": ContextSize.K32})

# --- Swift-tuned Inkling 2 candidates ---------------------------------
# - both are Swift Inkling 2 Mini; the upstream card recommends temperature 1.0, top-k 20, top-p 0.95,
#   min-p 0.0 with thinking on at maximum effort, which `swift-inkling.ini` carries
SWIFT_INKLING_IQ3_S = with_extra(
    model_base(model_cfg.path("llamacpp/ista_Swift-Inkling-2-Mini-IQ3_S").name, "swift-inkling.ini"),
    **{"reasoning-effort": "max"},
)
SWIFT_INKLING_IQ3_S_32K = with_extra(SWIFT_INKLING_IQ3_S, **{"ctx-size": ContextSize.K32})
SWIFT_INKLING_IQ3_XXS = with_extra(
    model_base(model_cfg.path("llamacpp/Swift-Inkling-2-Mini-IQ3_XXS").name, "swift-inkling.ini"),
    **{"reasoning-effort": "max"},
)
SWIFT_INKLING_IQ3_XXS_32K = with_extra(SWIFT_INKLING_IQ3_XXS, **{"ctx-size": ContextSize.K32})


# --- selected ----------------------------------------------------------


LLAMACPP_PROFILES: dict[str, LLMProfile] = {
    "swift15": SWIFT15_MTP_NGRAM,
    "swift15-8k": SWIFT15_MTP_NGRAM_8K,
    "swift15-hrx": SWIFT15_HRX,
    "inkling": INKLING_32K,
}

LLAMACPP_BENCHMARK_PROFILES: dict[str, LLMProfile] = {
    "swift15-ngram-legacy": SWIFT15_MTP_NGRAM_LEGACY,
    "swift15-ngram-upstream": SWIFT15_MTP_NGRAM,
    "swift15-mtp-notemplate": SWIFT15_MTP_NOTEMPLATE,
    "swift15-mtp-medium": SWIFT15_MTP_MEDIUM,
    "swift15-nospec": SWIFT15_NOSPEC,
    "swift15-f16-kv": SWIFT15_F16_KV,
    "swift15-noreason": SWIFT15_NOREASON,
    "swift15-nofa": SWIFT15_NOFA,
    "inkling-swift-ista-iq3s": SWIFT_INKLING_IQ3_S_32K,
    "inkling-swift-iq3xxs": SWIFT_INKLING_IQ3_XXS_32K,
}
# - one merge of the launcher's profiles and the benchmark-only ones: a benchmark addresses both by name
ALL_LLAMACPP_PROFILES: dict[str, LLMProfile] = {**LLAMACPP_PROFILES, **LLAMACPP_BENCHMARK_PROFILES}
