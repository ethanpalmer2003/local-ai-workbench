"""Render declared language support for every speech checkpoint as one page.

Declared coverage only: a cell says a model lists the language, never that it transcribes it well.
"""

from pathlib import Path
from typing import Any

from src.config import launcher_profiles as profile_cfg
from src.config import project_config as project_cfg
from src.config.models import api as model_cfg
from src.config.models import model_languages
from src.shared.io.generated_page import metadata_lines, page_arguments, publish

OUTPUT = project_cfg.GENERATED_LANGUAGE_MATRIX_PAGE
HEADER = "| Model | Stage | " + " | ".join(profile_cfg.PRACTICE_LANGUAGES) + " | Declared | Tiers |"
HEADER_RULE = "| --- | --- | " + " | ".join(":-:" for _ in profile_cfg.PRACTICE_LANGUAGES) + " | ---: | --- |"


def _codes(entry) -> set[str]:
    """Every language and locale base code a checkpoint lists."""
    listed = [*(entry["languages"] or []), *entry["locales"]]
    return {model_languages.normalized(code).split("-")[0] for code in listed}


def _stage(entry) -> str:
    return "+".join(task for task in ("asr", "tts") if task in entry["tasks"])


def _tiers(entry) -> str:
    tiers = entry.get("coverage_tiers") or {}
    if not tiers:
        return "declared"
    return ", ".join(f"{tier} {len(codes)}" for tier, codes in tiers.items())


def _rows(catalog) -> list[dict[str, Any]]:
    """One row per speech checkpoint, practice languages marked from its declared codes."""
    rendered = []
    for entry in catalog["models"]:
        if not set(entry["tasks"]) & {"asr", "tts"}:
            continue
        codes = _codes(entry)
        unknown = entry["languages"] is None
        rendered.append(
            {
                "name": entry["name"],
                "stage": _stage(entry),
                "cells": {
                    code: ("" if unknown else ("yes" if code in codes else ""))
                    for code in profile_cfg.PRACTICE_LANGUAGES
                },
                "declared": "unknown" if unknown else len(entry["languages"]),
                "tiers": _tiers(entry),
            }
        )
    return rendered


def _render(catalog) -> str:
    rendered = _rows(catalog)
    missing = [row["name"] for row in rendered if row["declared"] == "unknown"]
    lines = [
        "# Language matrix",
        "",
        *metadata_lines(
            "src.tools.reporting.language_matrix",
            "Show declared language coverage for each speech checkpoint across practice languages.",
            f"`{project_cfg.repo_relative(model_languages.CATALOG_PATH)}` and the practice language list in "
            f"`{project_cfg.repo_relative(Path(profile_cfg.__file__))}`.",
        ),
        "",
        "Declared support only: a mark lists a language, not measured accuracy.",
        "",
        HEADER,
        HEADER_RULE,
    ]
    for row in rendered:
        cells = " | ".join(str(row["cells"][code]) for code in profile_cfg.PRACTICE_LANGUAGES)
        lines.append(f"| {row['name']} | {row['stage']} | {cells} | {row['declared']} | {row['tiers']} |")
    lines += [
        "",
        f"{len(rendered)} speech checkpoints. Practice languages are "
        + ", ".join(profile_cfg.PRACTICE_LANGUAGES)
        + ".",
        "`Declared` counts listed languages. `Tiers` names coverage tiers where a checkpoint publishes them.",
        "Unknown: " + (", ".join(missing) if missing else "none") + ".",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = page_arguments(__doc__, argv)
    catalog = model_languages.read_catalog()
    text = _render(catalog)
    status = publish(OUTPUT, text, args.check, "src.tools.reporting.language_matrix")
    if status == 0 and not args.check:
        print(f"[INFO] {len(_rows(catalog))} speech checkpoints, {len(model_cfg.models_for('asr'))} ASR weights")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
