"""Render the LLM inference engine roster as one page.

Status, membership and support classification come from `inference_engines.yaml`. This page is the
reading of that file, never a second copy of the facts. Every claim in a row is one the data file
already makes. The Ladder column reads the tracked `engine-evidence.json` snapshot that
`src.tools.reporting.evidence_ladder` writes from benchmark artifacts, so this page keeps tracked
inputs only.
Rows order from generic to specific support: generic, vendor, architecture, card, then focus, then
status (serving, behind, paused, blocked, broken, then untested).
"""

import json
from pathlib import Path
from urllib.parse import urlsplit

from src.config import project_config as project_cfg
from src.config.shared import inference_engines as engines
from src.shared.io.generated_page import metadata_lines, page_arguments, publish
from src.tools.reporting.evidence_ladder import SNAPSHOT, ladder_cell

OUTPUT = project_cfg.GENERATED_ENGINES_PAGE
HEADER = (
    "| Engine | Focus | Specificity | Targets | MoE | Status | Variants | As of | Builds | Backend here "
    "| Model format | Model sources | OS | GPU | Evidence | Cause | Revisit | Ladder | Links |"
)
HEADER_RULE = "|" + " --- |" * (HEADER.count("|") - 1)
ORDER = (
    engines.EngineStatus.WORKING,
    engines.EngineStatus.BEHIND,
    engines.EngineStatus.PAUSED,
    engines.EngineStatus.BLOCKED,
    engines.EngineStatus.BROKEN,
    engines.EngineStatus.UNTESTED,
)


def _rows(records: list[engines.Engine]) -> list[engines.Engine]:
    """Every engine ordered by support specificity, then focus, then status."""
    return sorted(
        records,
        key=lambda entry: (
            engines.SPECIFICITIES.index(entry.specificity),
            engines.FOCUSES.index(entry.focus),
            ORDER.index(entry.status),
            entry.engine.casefold(),
        ),
    )


def _variant_cell(entry: engines.Engine) -> str:
    """Compact sparse overrides. absent scopes inherit the row status."""
    return ", ".join(
        f"{'+'.join(value for value in (variant.os, variant.build, variant.gpu) if value)}: {variant.status.value}"
        for variant in entry.variants
    )


def _ladder_cells(path: Path = SNAPSHOT) -> dict[str, str]:
    """The per-engine ladder cells from the tracked snapshot, or none when it is absent."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    entries = payload.get("engines") if isinstance(payload, dict) else None
    if not isinstance(entries, dict):
        return {}
    return {
        str(engine): ladder_cell(entry)
        for engine, entry in entries.items()
        if isinstance(entry, dict) and entry.get("rung") and entry.get("date")
    }


def _link_label(url: str) -> str:
    parts = urlsplit(url)
    return (parts.netloc + parts.path.rstrip("/")) or url


def _url_cell(urls: tuple[str, ...]) -> str:
    return " · ".join(f"[{_link_label(url)}]({url})" for url in urls)


def _link_cell(entry: engines.Engine) -> str:
    return _url_cell(entry.links)


def _model_source_cell(entry: engines.Engine) -> str:
    return _url_cell(entry.model_sources)


def _render(records: list[engines.Engine], ladder: dict[str, str] | None = None) -> str:
    ordered = _rows(records)
    cells_by_engine = _ladder_cells() if ladder is None else ladder
    counts = {status: sum(1 for entry in ordered if entry.status is status) for status in ORDER}
    lines = [
        "# LLM inference engines",
        "",
        *metadata_lines(
            "src.tools.reporting.engine_roster",
            "List LLM inference engines with support, status, evidence, model format, sources and links.",
            f"`{project_cfg.repo_relative(engines.RECORDS_PATH)}` and the tracked "
            f"`{project_cfg.repo_relative(project_cfg.ENGINE_EVIDENCE_SNAPSHOT)}` snapshot from the evidence ladder.",
        ),
        "The Ladder column comes from the [evidence ladder](GENERATED-EVIDENCE-LADDER.md).",
        f"Rows sort by support specificity ({', '.join(engines.SPECIFICITIES)}), focus "
        f"({', '.join(engines.FOCUSES)}) and status. MoE marks `moe_optimized`.",
        "",
        HEADER,
        HEADER_RULE,
    ]
    for entry in ordered:
        cells = (
            entry.engine,
            entry.focus,
            entry.specificity,
            ", ".join(entry.targets),
            "optimized" if entry.moe_optimized else "",
            entry.status.value,
            _variant_cell(entry),
            entry.as_of or "",
            "+".join(entry.builds),
            entry.backends or "",
            entry.model_format or "",
            _model_source_cell(entry),
            "+".join(entry.os),
            "+".join(entry.gpu),
            entry.evidence,
            entry.cause or "",
            entry.revisit or "",
            cells_by_engine.get(entry.engine, ""),
            _link_cell(entry),
        )
        lines.append("| " + " | ".join(cell.replace("|", "/") for cell in cells) + " |")
    lines += [
        "",
        " · ".join(f"{counts[status]} {status.value}" for status in ORDER) + f". {len(ordered)} engines.",
        "A behind, paused, blocked or broken row states why and what would change it. "
        "An untested row states its route.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = page_arguments(__doc__, argv)
    text = _render(engines.engines(family="llm"))
    status = publish(OUTPUT, text, args.check, "src.tools.reporting.engine_roster")
    if status == 0 and not args.check:
        print(f"[INFO] {len(_rows(engines.engines(family='llm')))} LLM inference engines")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
