"""Every place pending work is recorded, and the state vocabulary each place uses."""

from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.shared import deferred as parked
from scripts.config.shared import inference_engines
from scripts.shared.tables import render_table

QUEUES = (
    ("notes/TODO.md", "decided work awaiting its turn"),
    (".agents/skills/custom/failure-modes/SKILL.md", "process failures and their guards"),
    ("notes/UPSTREAM-INDEX.md", "upstream symptoms and the local response"),
    ("scripts/config/shared/deferred.yaml", "parked things, joined by subject"),
    ("scripts/config/shared/linux/linux_work.yaml", "Linux validation work"),
    ("scripts/config/shared/inference_engines.yaml", "where each inference engine stands"),
)

SELF = "self"
AUTHORIZATION = "authorization"
DECISION = "decision"
EXTERNAL = "external condition"
NEEDS = (SELF, AUTHORIZATION, DECISION, EXTERNAL)
SECTION_NEEDS: dict[str, dict[str, str]] = {
    "notes/TODO.md": {
        "Measure engines and models": AUTHORIZATION,
        "Add or screen engines and models": AUTHORIZATION,
        "Watch for releases": AUTHORIZATION,
        "Work on my own code": SELF,
    },
    ".agents/skills/custom/failure-modes/SKILL.md": {"Guarded": SELF, "Unguarded": SELF},
    "notes/UPSTREAM-INDEX.md": {"Fixed locally": SELF, "No local fix": SELF},
}
FILE_NEEDS = {
    "scripts/config/shared/deferred.yaml": EXTERNAL,
    "scripts/config/shared/linux/linux_work.yaml": EXTERNAL,
    "scripts/config/shared/inference_engines.yaml": EXTERNAL,
}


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
    if path.endswith(("deferred.yaml", "linux_work.yaml")):
        kinds = ", ".join(item.value for item in parked.DeferredKind)
        causes = ", ".join(item.value for item in parked.CauseKind)
        return f"kind: {kinds}; cause: {causes} plus its detail"
    if path.endswith("inference_engines.yaml"):
        return ", ".join(item.value for item in inference_engines.EngineStatus)
    return _headings(project_cfg.BASE_DIR / path)


def _needs(path: str) -> str:
    """What starting the work in one queue waits on, per section for documents."""
    if path in FILE_NEEDS:
        return FILE_NEEDS[path]
    sections = SECTION_NEEDS[path]
    headings = _heading_list(project_cfg.BASE_DIR / path)
    return " / ".join(f"{heading}: {sections[heading]}" for heading in headings)


def _queues() -> list[Queue]:
    """Every work queue with its states and needs, in registry order."""
    return [Queue(path, holds, _states(path), _needs(path)) for path, holds in QUEUES]


def _report() -> str:
    """The registry as an aligned table, for the console or an answer."""
    rows = [[queue.path, queue.holds, queue.needs, queue.states] for queue in _queues()]
    return render_table(rows, ["queue", "holds", "needs", "states"])


def main() -> int:
    print(_report())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
