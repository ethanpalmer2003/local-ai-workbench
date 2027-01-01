"""Render the inference-engine evidence ladder and its per-engine snapshot.

The page reads benchmark run artifacts under the benchmark output directory: `bug_hunt`, `feature_impl`,
`coding_agent` and `inference_engines`. Records group by engine and model stack, and the roster lists the
highest passing rung as current while superseding lower passing rungs. The snapshot carries one ladder cell
per engine, so the roster page keeps tracked inputs.
"""

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from src.benchmarks.shared import evidence
from src.config import project_config as project_cfg
from src.config.shared import evidence_ladder as evidence_rules
from src.shared.io.generated_page import metadata_lines, page_arguments, publish
from src.shared.io.paths import display_path

OUTPUT = project_cfg.GENERATED_EVIDENCE_LADDER_PAGE
SNAPSHOT = project_cfg.ENGINE_EVIDENCE_SNAPSHOT
CURRENT_HEADER = "| Stack | Rung | Date | Run | Detail |"
CURRENT_RULE = "| --- | --- | --- | --- | --- |"
ENGINE_HEADER = "| Engine | Ladder |"
ENGINE_RULE = "| --- | --- |"
SUPERSEDED_HEADER = "| Stack | Superseded rung | Date | Run | Superseded by | Detail |"
SUPERSEDED_RULE = "| --- | --- | --- | --- | --- | --- |"
FAILED_HEADER = "| Stack | Rung | Date | Run | Detail |"
FAILED_RULE = "| --- | --- | --- | --- | --- |"


def _cell(value: object) -> str:
    return str(value).replace("|", "/")


def _row(cells: Iterable[object]) -> str:
    return "| " + " | ".join(_cell(cell) for cell in cells) + " |"


def _stack_text(stack: tuple[str, str]) -> str:
    engine, model = stack
    if engine and model:
        return f"{engine} / {model}"
    return engine or model or "unknown"


def _engine_entries(records: list[evidence.Evidence]) -> dict[str, dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    for engine, resolution in evidence.current_by_engine(records).items():
        current = resolution.current
        if current is None:
            continue
        superseded = evidence.superseded_rungs(resolution)
        entries[engine] = {
            "rung": current.rung.value,
            "date": current.date,
            "run_id": current.run_id,
            "supersedes": superseded,
        }
    return dict(sorted(entries.items()))


def _snapshot_text(records: list[evidence.Evidence]) -> str:
    """The tracked per-engine ladder snapshot the roster renders."""
    payload = {"_generated_by": "python -m src.tools.reporting.evidence_ladder", "engines": _engine_entries(records)}
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def ladder_cell(entry: dict[str, Any]) -> str:
    """One roster cell: current rung and date, then any rungs it supersedes."""
    text = f"{entry['rung']} {entry['date']}"
    if entry.get("supersedes"):
        text += f" (supersedes {', '.join(entry['supersedes'])})"
    return text


def _render(records: list[evidence.Evidence]) -> str:
    """The ladder page for every collected record."""
    resolutions = evidence.resolve(records)
    current_rows = [
        _row(
            (
                _stack_text(item.stack),
                item.current.rung.value,
                item.current.date,
                item.current.run_id,
                item.current.detail,
            )
        )
        for item in resolutions
        if item.current is not None
    ]
    current_rows.sort()
    superseded_rows = [
        _row(
            (
                _stack_text(item.stack),
                old.rung.value,
                old.date,
                old.run_id,
                item.current.run_id if item.current else "",
                old.detail,
            )
        )
        for item in resolutions
        for old in item.superseded
    ]
    failed_rows = [
        _row((_stack_text(item.stack), old.rung.value, old.date, old.run_id, old.detail))
        for item in resolutions
        for old in item.failed
    ]
    failed_rows.sort()
    engine_rows = [_row((engine, ladder_cell(entry))) for engine, entry in _engine_entries(records).items()]
    ladders = " < ".join(f"`{rung.value}`" for rung in evidence_rules.ORDER)
    source = display_path(project_cfg.BENCHMARK_OUTPUT_DIR) + "/"
    lines = [
        "# LLM engine evidence ladder",
        "",
        *metadata_lines(
            "src.tools.reporting.evidence_ladder",
            "Show current, superseded and failed benchmark evidence for each inference engine and model stack.",
            f"Benchmark run artifacts under `{source}` and the rung order in "
            f"`{project_cfg.repo_relative(Path(evidence_rules.__file__))}`.",
        ),
        "",
        "A passing run at the highest rung is current for its engine and model stack. Every other passing run of "
        "that stack is superseded by it. Failed runs never supersede. The stack key is the canonical engine and "
        "model names.",
        "",
        f"Rungs, lowest to highest: {ladders}.",
        "",
        "## By engine",
        "",
        ENGINE_HEADER,
        ENGINE_RULE,
        *engine_rows,
        "",
        "## Current evidence",
        "",
        CURRENT_HEADER,
        CURRENT_RULE,
        *current_rows,
        "",
        "## Superseded",
        "",
        SUPERSEDED_HEADER,
        SUPERSEDED_RULE,
        *superseded_rows,
        "",
        "## Failed attempts",
        "",
        FAILED_HEADER,
        FAILED_RULE,
        *failed_rows,
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = page_arguments(__doc__, argv)
    records = evidence.collect()
    status = publish(OUTPUT, _render(records), args.check, "src.tools.reporting.evidence_ladder")
    status = max(status, publish(SNAPSHOT, _snapshot_text(records), args.check, "src.tools.reporting.evidence_ladder"))
    if status == 0 and not args.check:
        print(f"[INFO] {len(records)} evidence records")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
