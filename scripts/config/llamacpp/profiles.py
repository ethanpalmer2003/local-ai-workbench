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
    ple: str | None = None
    dense: bool = False


def _with_extra(base: LLMProfile, **extra: str) -> LLMProfile:
    return replace(base, extra_args={**base.extra_args, **extra})


def _with_flags(base: LLMProfile, *flags: str) -> LLMProfile:
    return replace(base, flags=(*base.flags, *flags))


def _model_base(model: str, ini: str) -> LLMProfile:
    return LLMProfile(model=model, ini=ini)


SPECULATION: dict[str, str] = {"spec-type": "draft-mtp,ngram-mod", "spec-draft-n-max": "2"}


def _qwen4_profile(label: str) -> LLMProfile:
    """The shared Qwen4 recipe: CPU PLE offload, 20 CPU MoE layers, speculation, reasoning on low."""
    base = _model_base(label, "qwen4.ini")
    base.ple = "llm/coding_models/Qwen4-35B-A3B-Q8_K_XL-PLE.gguf"
    return _with_flags(
        _with_extra(
            base,
            **{
                "-ot": "per_layer_token_embd=CPU",
                "n-cpu-moe": "20",
                "ctx-size": str(contexts.REPO_WORK),
                "reasoning-effort": "low",
                **SPECULATION,
            },
        ),
        "--reasoning",
        "on",
    )


QWEN4_DEFAULTS = _qwen4_profile("llm/coding_models/Qwen4-35B-A3B-UD-IQ4_XS.gguf")

GLIMMER_BASE = replace(_model_base("llm/coding_models/Muse-Glimmer-1.5-30B-UD-IQ3_XXS.gguf", "glimmer.ini"), dense=True)
GLIMMER_DEFAULTS = _with_flags(
    _with_extra(GLIMMER_BASE, **{"ctx-size": str(contexts.REPO_WORK), "reasoning-effort": "low", "fit": "off"}),
    "--reasoning",
    "on",
)
GLIMMER_OFFLOAD = _with_flags(
    _with_extra(
        GLIMMER_BASE, **{"ctx-size": str(contexts.REPO_WORK), "reasoning-effort": "low", "fit": "off", "n-cpu-ffn": "1"}
    ),
    "--reasoning",
    "on",
)

LLAMACPP_PROFILES: dict[str, LLMProfile] = {
    "qwen4": QWEN4_DEFAULTS,
    "glimmer": GLIMMER_DEFAULTS,
    "glimmer-offload": GLIMMER_OFFLOAD,
}

ALL_LLAMACPP_PROFILES: dict[str, LLMProfile] = dict(LLAMACPP_PROFILES)
