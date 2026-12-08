from dataclasses import dataclass, field, replace
from enum import StrEnum

from scripts.config.shared import contexts


class ContextSize(StrEnum):
    K16 = "16384"
    # - quick screen default and meaningful test default, from scripts/config/shared/contexts.py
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
    # - a catalog label. `LlamaConfig` resolves it to the installed file, so a model moved to another
    #   owner group is one label rewrite for `model_admin`
    model: str
    ini: str
    extra_args: dict[str, str] = field(default_factory=dict)
    # - bare switches with no value, rendered after the flags the INI and extra_args produce
    flags: tuple[str, ...] = ()


def with_extra(base: LLMProfile, **extra: str) -> LLMProfile:
    return replace(base, extra_args={**base.extra_args, **extra})


def with_flags(base: LLMProfile, *flags: str) -> LLMProfile:
    return replace(base, flags=(*base.flags, *flags))


def model_base(model: str, ini: str) -> LLMProfile:
    return LLMProfile(model=model, ini=ini)


# --- common bases ------------------------------------------------------

BASE: dict[str, str] = {"ctx-size": ContextSize.K96}

# - MTP draft depth plus the n-gram drafter, shared by every profile that turns speculation on.
#   `spec-draft-n-max` is the MTP depth and the only MTP knob: the head count comes from the GGUF's
#   nextn layers. The three `spec-ngram-mod-*` values are the engine's own defaults, pinned here so an
#   upstream default change cannot move them silently. Only `spec-type` is what turns the drafter on.
SPECULATION: dict[str, str] = {
    "spec-type": "draft-mtp,ngram-mod",
    "spec-draft-n-max": "2",
    "spec-ngram-mod-n-min": "48",
    "spec-ngram-mod-n-max": "64",
    "spec-ngram-mod-n-match": "24",
}
NGRAM_BASE = {**BASE, **SPECULATION}


# --- Inkling 2 Mini ----------------------------------------------------
# - looped MoE: no MTP or ngram speculation, and Unsloth's guide asks for temperature 1.0, top-p 1.0,
#   top-k 0 and min-p 0.0, which the INI carries as the server default
INKLING_BASE = model_base("llamacpp/unsloth_Inkling-2-Mini-UD-IQ3_XXS", "inkling-q3.ini")
INKLING_32K = with_extra(INKLING_BASE, **{"ctx-size": str(contexts.QUICK)})


# --- Swift-tuned Inkling 2 candidates ---------------------------------
# - both are Swift Inkling 2 Mini. The upstream card recommends temperature 1.0, top-k 20, top-p 0.95,
#   min-p 0.0 with thinking on at maximum effort, which `swift-inkling.ini` carries
def swift_inkling(model: str) -> LLMProfile:
    """One sampling/reasoning recipe for each Swift weight file."""
    return with_extra(model_base(model, "swift-inkling.ini"), **{"reasoning-effort": "max"})


SWIFT_INKLING_IQ3_S = swift_inkling("llamacpp/ista_Swift-Inkling-2-Mini-IQ3_S")
SWIFT_INKLING_IQ3_S_32K = with_extra(SWIFT_INKLING_IQ3_S, **{"ctx-size": str(contexts.QUICK)})
SWIFT_INKLING_IQ3_XXS = swift_inkling("llamacpp/Swift-Inkling-2-Mini-IQ3_XXS")
SWIFT_INKLING_IQ3_XXS_32K = with_extra(SWIFT_INKLING_IQ3_XXS, **{"ctx-size": str(contexts.QUICK)})

# --- Qwen4 35B-A3B ------------------------------------------------------
# - 36.2 GB over 16 GB VRAM: the profile loads the same Unsloth UD-Q4_K_XL pack Strata runs, keeps the
#   per-layer token embedding on CPU and mmaps the weights from SSD (`--load-mode mmap --lazy-mode on
#   -ot per_layer_token_embd=CPU`), at 1.0/0.95/20/0.0
# - the 23.6 GB main shard cannot fit the 16 GB card, so `--n-cpu-moe 20` leaves about 15.3 GB of
#   weights on the GPU and the first 20 layers' experts on the CPU. The value is a fit estimate, with a
#   sweep pending before any speed row
# - the GGUF carries blk.40.nextn MTP heads, so the same profile enables draft-mtp and ngram-mod
# - its chat template rejects the server-wide `reasoning-effort medium`, and rejects thinking on with
#   effort off, so this profile states both: high effort with thinking enabled, the pair the template
#   checks against each other
QWEN4_DEFAULTS = with_flags(
    with_extra(
        model_base("strata/Qwen4-35B-A3B-UD-Q4_K_XL", "qwen4.ini"),
        **{
            # - the global table sets --load-mode none. This model mmaps its 36.2 GB from SSD
            "load-mode": "mmap",
            "lazy-mode": "on",
            "-ot": "per_layer_token_embd=CPU",
            "n-cpu-moe": "20",
            "ctx-size": str(contexts.QUICK),
            "reasoning-effort": "high",
            **SPECULATION,
        },
    ),
    "--reasoning",
    "on",
)
# - the same recipe at the whole-repo floor. Only the context changes
QWEN4_REPO = with_extra(QWEN4_DEFAULTS, **{"ctx-size": str(contexts.REPO_WORK)})


# --- selected ----------------------------------------------------------


LLAMACPP_PROFILES: dict[str, LLMProfile] = {"inkling": INKLING_32K, "qwen4": QWEN4_DEFAULTS, "qwen4-repo": QWEN4_REPO}

LLAMACPP_BENCHMARK_PROFILES: dict[str, LLMProfile] = {
    "inkling-swift-ista-iq3s": SWIFT_INKLING_IQ3_S_32K,
    "inkling-swift-iq3xxs": SWIFT_INKLING_IQ3_XXS_32K,
}
# - one merge of the launcher's profiles and the benchmark-only ones: a benchmark addresses both by name
ALL_LLAMACPP_PROFILES: dict[str, LLMProfile] = {**LLAMACPP_PROFILES, **LLAMACPP_BENCHMARK_PROFILES}
