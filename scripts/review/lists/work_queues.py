"""Every place pending work is recorded, and the state vocabulary each place uses.

Four documents a person reads (decided work, process failures, undecided choices,
upstream symptoms) and two data files code joins (the parked registry the capability
matrix reads by subject, the engine roster). The vocabulary is read from each owner:
section headings for the documents, the enums for the data files. Nothing here
restates a value another module owns, and GROUPINGS-INDEX names this module as the
registry owner.
"""

from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.shared import deferred as parked
from scripts.config.shared import inference_engines
from scripts.shared.tables import render_table

QUEUES = (
    ("notes/TODO.md", "decided work awaiting its turn"),
    (".agents/FAILURES.md", "process failures and their guards"),
    ("notes/OPEN-QUESTIONS.md", "choices not yet made"),
    ("notes/UPSTREAM-INDEX.md", "upstream symptoms and the local response"),
    ("scripts/config/shared/deferred.yaml", "parked things, joined by subject"),
    ("scripts/config/shared/inference_engines.yaml", "where each inference engine stands"),
)


@dataclass(frozen=True)
class Queue:
    """One place pending work is recorded: its file, what it holds, and its states."""

    path: str
    holds: str
    states: str


def _headings(path: Path) -> str:
    """The level-two section headings of a document, joined in file order."""
    text = path.read_text(encoding="utf-8")
    return " / ".join(line[3:].strip() for line in text.splitlines() if line.startswith("## "))


def _states(path: str) -> str:
    """The state vocabulary of one queue, read from its owner."""
    if path.endswith("deferred.yaml"):
        kinds = ", ".join(item.value for item in parked.DeferredKind)
        causes = ", ".join(item.value for item in parked.DeferredCause)
        return f"kind: {kinds}; cause: {causes}"
    if path.endswith("inference_engines.yaml"):
        return ", ".join(item.value for item in inference_engines.EngineStatus)
    return _headings(project_cfg.BASE_DIR / path)


def queues() -> list[Queue]:
    """Every work queue with its states, in registry order."""
    return [Queue(path, holds, _states(path)) for path, holds in QUEUES]


def report() -> str:
    """The registry as an aligned table, for the console or an answer."""
    return render_table([[queue.path, queue.holds, queue.states] for queue in queues()], ["queue", "holds", "states"])


def main() -> int:
    print(report())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
