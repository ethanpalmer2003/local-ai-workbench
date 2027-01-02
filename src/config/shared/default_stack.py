"""The default coding stack and the stats its justification cites, read from one YAML owner.

The harness pick, backend pick, model, context, and every measured number behind the
justification live in the `default_stack` section of `inference_engines.yaml`. Reason and evidence
prose there may interpolate any stack field or stat key. Loading refuses a placeholder that
resolves to nothing, so a renamed stat fails here instead of rendering a justification that cites
a number nobody covers.
"""

import string
from dataclasses import dataclass

from src.config.shared import inference_engines as engines

RECORDS_PATH = engines.RECORDS_PATH
REQUIRED_STACK = ("harness", "backend", "fallback_backend", "model", "context", "context_label", "pack_gb")
REQUIRED_STATS = (
    "llama_iq4xs_32k_tok_s",
    "llama_q4kxl_32k_tok_s",
    "k_quant_cost_32k",
    "strata_128k_tok_s",
    "llama_128k_tok_s",
    "polystrata_decode_tok_s",
    "polystrata_prefill_tok_s",
    "strata_decode_tok_s",
    "strata_prefill_tok_s",
    "coding_tasks_solved",
    "coding_tasks_total",
    "coding_run_date",
    "pi_prompt_tokens",
    "native_prompt_tokens",
)


@dataclass(frozen=True)
class Stat:
    """One measured number the justification may cite, with the label its table row shows."""

    label: str
    value: str


@dataclass(frozen=True)
class Reason:
    """One numbered answer to why this stack, rendered with the stack's own numbers."""

    title: str
    text: str


@dataclass(frozen=True)
class Evidence:
    """One cited record, linked from the generated page."""

    label: str
    path: str
    text: str


@dataclass(frozen=True)
class DefaultStack:
    """The picks and the numbers, validated as one record."""

    harness: str
    backend: str
    fallback_backend: str
    model: str
    context: int
    context_label: str
    pack_gb: str
    as_of: str
    stats: dict[str, Stat]
    reasons: tuple[Reason, ...]
    evidence: tuple[Evidence, ...]
    revisit: tuple[str, ...]

    def values(self) -> dict[str, str]:
        """Every name prose may interpolate: the stack fields plus each stat's value."""
        fields = {
            "harness": self.harness,
            "backend": self.backend,
            "fallback_backend": self.fallback_backend,
            "model": self.model,
            "context": str(self.context),
            "context_label": self.context_label,
            "pack_gb": self.pack_gb,
            "as_of": self.as_of,
        }
        return fields | {key: stat.value for key, stat in self.stats.items()}

    def fill(self, text: str) -> str:
        """The text with every placeholder replaced by the pick or stat it names."""
        return text.format_map(self.values())

    def prose(self) -> list[str]:
        """Every templated string in the record, titles and labels included."""
        texts = [stat.label for stat in self.stats.values()]
        texts += [item.title for item in self.reasons] + [item.text for item in self.reasons]
        texts += [item.label for item in self.evidence] + [item.text for item in self.evidence]
        return texts + list(self.revisit)


def _placeholders(text: str) -> set[str]:
    """The top-level field names a format string interpolates."""
    return {field.split(".")[0].split("[")[0] for _, field, _, _ in string.Formatter().parse(text) if field}


def _check_placeholders(stack: DefaultStack) -> None:
    known = set(stack.values())
    for text in stack.prose():
        unknown = sorted(_placeholders(text) - known)
        if unknown:
            raise ValueError(f"Default stack prose names unknown field(s): {', '.join(unknown)}")


def _required(raw: dict[str, object], fields: tuple[str, ...], where: str) -> None:
    missing = [field for field in fields if raw.get(field) in (None, "")]
    if missing:
        raise ValueError(f"{where} is missing: {', '.join(missing)}")


def load() -> DefaultStack:
    """The default stack record, validated so a typo cannot drop a pick or a cited stat."""
    raw = engines.default_stack_data()
    if not isinstance(raw, dict):
        raise ValueError("Default stack must be a mapping")
    stack_raw = raw.get("stack") or {}
    _required(stack_raw, REQUIRED_STACK, "stack")
    stats_raw = raw.get("stats") or {}
    missing_stats = [key for key in REQUIRED_STATS if key not in stats_raw]
    if missing_stats:
        raise ValueError(f"inference_engines.yaml default_stack is missing stat(s): {', '.join(missing_stats)}")
    stats: dict[str, Stat] = {}
    for key, entry in stats_raw.items():
        _required(entry, ("label", "value"), f"stat {key}")
        stats[str(key)] = Stat(label=str(entry["label"]), value=str(entry["value"]))
    stack = DefaultStack(
        harness=str(stack_raw["harness"]),
        backend=str(stack_raw["backend"]),
        fallback_backend=str(stack_raw["fallback_backend"]),
        model=str(stack_raw["model"]),
        context=int(stack_raw["context"]),
        context_label=str(stack_raw["context_label"]),
        pack_gb=str(stack_raw["pack_gb"]),
        as_of=str(raw.get("as_of", "")),
        stats=stats,
        reasons=tuple(Reason(title=str(item["title"]), text=str(item["text"])) for item in raw.get("reasons") or []),
        evidence=tuple(
            Evidence(label=str(item["label"]), path=str(item["path"]), text=str(item["text"]))
            for item in raw.get("evidence") or []
        ),
        revisit=tuple(str(item) for item in raw.get("revisit") or []),
    )
    if not str(raw.get("as_of", "")):
        raise ValueError("inference_engines.yaml default_stack is missing: as_of")
    if not stack.reasons or not stack.evidence or not stack.revisit:
        raise ValueError("Default stack needs reasons, evidence, and revisit triggers")
    _check_placeholders(stack)
    return stack
