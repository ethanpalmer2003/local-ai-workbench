"""--- common bases ------------------------------------------------------."""

from dataclasses import dataclass, field, replace

from scripts.config.shared import contexts


@dataclass
class LLMProfile:
    """a catalog label. `LlamaConfig` resolves it to the installed file, so a model moved to another.

      owner group is one label rewrite for `model_admin`.
    bare switches with no value, rendered after the flags the INI and extra_args produce
    """

    model: str
    ini: str
    extra_args: dict[str, str] = field(default_factory=dict)
    flags: tuple[str, ...] = ()


def _with_extra(base: LLMProfile, **extra: str) -> LLMProfile:
    return replace(base, extra_args={**base.extra_args, **extra})


def _with_flags(base: LLMProfile, *flags: str) -> LLMProfile:
    return replace(base, flags=(*base.flags, *flags))


def _model_base(model: str, ini: str) -> LLMProfile:
    return LLMProfile(model=model, ini=ini)


SPECULATION: dict[str, str] = {
    "spec-type": "draft-mtp,ngram-mod",
    "spec-draft-n-max": "2",
    "spec-ngram-mod-n-min": "48",
    "spec-ngram-mod-n-max": "64",
    "spec-ngram-mod-n-match": "24",
}


INKLING_BASE = _model_base("llamacpp/unsloth_Inkling-2-Mini-UD-IQ3_XXS", "inkling-q3.ini")
INKLING_32K = _with_extra(INKLING_BASE, **{"ctx-size": str(contexts.QUICK)})


_QWEN4_BASE = _model_base("strata/Qwen4-35B-A3B-UD-IQ4_XS", "qwen4.ini")
QWEN4_DEFAULTS = _with_flags(
    _with_extra(
        _QWEN4_BASE,
        **{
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
QWEN4_REPO = _with_extra(QWEN4_DEFAULTS, **{"ctx-size": str(contexts.REPO_WORK)})


LLAMACPP_PROFILES: dict[str, LLMProfile] = {"inkling": INKLING_32K, "qwen4": QWEN4_DEFAULTS, "qwen4-repo": QWEN4_REPO}

ALL_LLAMACPP_PROFILES: dict[str, LLMProfile] = dict(LLAMACPP_PROFILES)
