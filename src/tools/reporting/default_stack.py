"""Render the default-stack justification page from `inference_engines.yaml`.

The page is a reading of that one file: the picks, the stats table, and the numbered reasons,
each filled with the numbers it cites. Editing a stat or a pick in the YAML and regenerating is
the only way the justification changes, so the committed page cannot silently go stale.
"""

import os
import textwrap
from pathlib import Path

from src.config import project_config as project_cfg
from src.config.shared import default_stack
from src.shared.io.generated_page import metadata_lines, page_arguments, publish

OUTPUT = project_cfg.GENERATED_DEFAULT_STACK_PAGE
WIDTH = 88


def _wrap(prefix: str, text: str, indent: str) -> list[str]:
    """One paragraph wrapped to the page width, continuation lines under its text."""
    return textwrap.wrap(
        prefix + text, width=WIDTH, subsequent_indent=indent, break_long_words=False, break_on_hyphens=False
    )


def _render(stack: default_stack.DefaultStack) -> str:
    """The whole page: picks, reasons with their numbers filled in, the stats, and the evidence."""
    lines = [
        "# Default local coding stack",
        "",
        *metadata_lines(
            "src.tools.reporting.default_stack",
            "Explain the default local coding stack picks, measured numbers, reasons and evidence.",
            f"`{project_cfg.repo_relative(default_stack.RECORDS_PATH)}`, read through "
            f"`{project_cfg.repo_relative(Path(default_stack.__file__))}`.",
        ),
        "",
    ]
    memory_link = os.path.relpath(project_cfg.MODEL_MEMORY_PAGE, OUTPUT.parent).replace(os.sep, "/")
    intro = (
        f"The default for local agent repo work is {stack.harness} driving {stack.backend} on "
        f"{stack.model}, at the {stack.context_label} context ({stack.context}). Both engines "
        "read the one pack, including its Q8_0 PLE shard, as "
        f"[model memory]({memory_link}) records. This page is the "
        "curated public evidence for that default, decided in "
        "[resolved questions](OPEN-QUESTIONS-RESOLVED.md). Numbers elsewhere keep their "
        "local-only artifacts, because builds and results keep changing and only this decision "
        "needs a public record. Treat every number here as read on its stated date for its "
        "stated build, not as a claim about later builds."
    )
    lines += textwrap.wrap(intro, width=WIDTH, break_long_words=False, break_on_hyphens=False)
    lines += ["", "## Why this stack", ""]
    for number, reason in enumerate(stack.reasons, start=1):
        prefix = f"{number}. **{stack.fill(reason.title)}.** "
        lines += _wrap(prefix, stack.fill(reason.text), "   ")
        lines.append("")
    lines += ["## Stats", "", "| Measurement | Value |", "| --- | --- |"]
    for stat in stack.stats.values():
        lines.append(f"| {stack.fill(stat.label)} | {stat.value} |")
    lines += ["", "## Evidence", ""]
    for item in stack.evidence:
        bullet = f"- [{stack.fill(item.label)}]({item.path}): {stack.fill(item.text)}"
        lines += _wrap(bullet, "", "  ")
    triggers = ", ".join(stack.fill(item) for item in stack.revisit)
    revisit = (
        f"Revisit this default when {triggers}. Until then the variable numbers stay in local "
        "run artifacts, and this page stays the public record of why the stack is what it is."
    )
    lines += [""] + textwrap.wrap(revisit, width=WIDTH, break_long_words=False, break_on_hyphens=False)
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = page_arguments(__doc__, argv)
    stack = default_stack.load()
    return publish(OUTPUT, _render(stack), args.check, "src.tools.reporting.default_stack")


if __name__ == "__main__":
    raise SystemExit(main())
