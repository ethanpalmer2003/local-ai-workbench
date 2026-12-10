"""Every place pending work is recorded, and the state vocabulary each place uses.

Four documents a person reads (decided work, process failures, undecided choices,
upstream symptoms) and two data files code joins (the parked registry the capability
matrix reads by subject, the engine roster). The vocabulary is read from each owner:
section headings for the documents, the enums for the data files. Nothing here
restates a value another module owns, and GROUPINGS-INDEX names this module as the
registry owner.

One vocabulary this module does own: what each section needs before work can start.
`self` runs unattended here, `authorization` needs the user's go-ahead for a live
test, install, or long run, `decision` is an open choice only the user settles, and
`external condition` waits on an OS, vendor, capacity, or upstream change. The
mapping is per section, because one file mixes kinds.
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

SELF = "self"
AUTHORIZATION = "authorization"
DECISION = "decision"
EXTERNAL = "external condition"
NEEDS = (SELF, AUTHORIZATION, DECISION, EXTERNAL)
# per document section. The test holds this mapping to the headings each file carries,
#   so a renamed or new section fails until it is classified here
SECTION_NEEDS: dict[str, dict[str, str]] = {
    "notes/TODO.md": {
        "Fix broken engines and models": AUTHORIZATION,
        "Add or screen engines and models": AUTHORIZATION,
        "Measure engines and models": AUTHORIZATION,
        "Work on my own code": SELF,
    },
    ".agents/FAILURES.md": {"Guarded": SELF, "Unguarded": SELF},
    "notes/OPEN-QUESTIONS.md": {"Unresolved": DECISION, "Superseded": SELF, "Deferred": EXTERNAL},
    "notes/UPSTREAM-INDEX.md": {"No rebuild": SELF, "Rebuild, implemented": SELF, "Rebuild, deferred": EXTERNAL},
}
# the two data files park on a revisit condition, never on a request made to the user
FILE_NEEDS = {"scripts/config/shared/deferred.yaml": EXTERNAL, "scripts/config/shared/inference_engines.yaml": EXTERNAL}


@dataclass(frozen=True)
class Queue:
    """One place pending work is recorded: its file, what it holds, its states, and its needs."""

    path: str
    holds: str
    states: str
    needs: str


def _heading_list(path: Path) -> list[str]:
    """The level-two section headings of a document, in file order."""
    text = path.read_text(encoding="utf-8")
    return [line[3:].strip() for line in text.splitlines() if line.startswith("## ")]


def _headings(path: Path) -> str:
    """The level-two section headings of a document, joined in file order."""
    return " / ".join(_heading_list(path))


def _states(path: str) -> str:
    """The state vocabulary of one queue, read from its owner."""
    if path.endswith("deferred.yaml"):
        kinds = ", ".join(item.value for item in parked.DeferredKind)
        causes = ", ".join(item.value for item in parked.DeferredCause)
        waits = ", ".join(item.value for item in parked.DeferredWait)
        return f"kind: {kinds}; cause: {causes}; wait: {waits}"
    if path.endswith("inference_engines.yaml"):
        statuses = ", ".join(item.value for item in inference_engines.EngineStatus)
        waits = ", ".join(item.value for item in inference_engines.EngineWait)
        return f"{statuses}; wait: {waits}"
    return _headings(project_cfg.BASE_DIR / path)


def _needs(path: str) -> str:
    """What starting the work in one queue waits on, per section for documents."""
    if path in FILE_NEEDS:
        return FILE_NEEDS[path]
    sections = SECTION_NEEDS[path]
    headings = _heading_list(project_cfg.BASE_DIR / path)
    return " / ".join(f"{heading}: {sections[heading]}" for heading in headings)


def queues() -> list[Queue]:
    """Every work queue with its states and needs, in registry order."""
    return [Queue(path, holds, _states(path), _needs(path)) for path, holds in QUEUES]


def report() -> str:
    """The registry as an aligned table, for the console or an answer."""
    rows = [[queue.path, queue.holds, queue.needs, queue.states] for queue in queues()]
    return render_table(rows, ["queue", "holds", "needs", "states"])


def main() -> int:
    print(report())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
