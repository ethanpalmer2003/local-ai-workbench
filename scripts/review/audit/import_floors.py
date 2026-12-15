"""Ban imports that point the wrong way between top-level areas under `scripts/`.

Areas sit in layers. `config` and `shared` are the floor: they may import each other and
third-party code, never a production area or the tests. Production areas (`launchers`,
`download`, `benchmarks`, `tools`, `review`) may import the floor and each other where the
work needs it, never the tests. `download` never imports a launcher: settings live in
`config` and shared process helpers in `shared`. `tools` sits below `review`, so the
maintenance tools never import the reviewer that judges them.

Most areas predate this rule, so the edges that already cross it are a reviewed baseline.
A new crossing fails, and moving an edge out means deleting it from the baseline.
"""

import argparse
import json
from collections.abc import Iterable

from scripts.review.core.config import REVIEW
from scripts.review.core.reuse import MAX_REPORTED
from scripts.shared.import_graph import import_graph
from scripts.shared.section_output import emit_findings

FOUNDATION = {"config", "shared"}
PRODUCTION = {"launchers", "download", "benchmarks", "tools", "review"}
BASELINE = REVIEW.import_floors_baseline


def area(module: str) -> str:
    """The top-level area under `scripts/`, or an empty string for a name outside it."""
    parts = module.split(".")
    return parts[1] if len(parts) > 2 else ""


def crossed(source_area: str, target_area: str) -> bool:
    """True when an import from one area to another points the wrong way."""
    if not source_area or not target_area or source_area == target_area:
        return False
    if source_area in FOUNDATION and target_area in PRODUCTION | {"tests"}:
        return True
    if source_area in PRODUCTION and target_area == "tests":
        return True
    if source_area == "download" and target_area == "launchers":
        return True
    return source_area == "tools" and target_area == "review"


def crossing_edges(edges: Iterable[tuple[str, str]]) -> set[str]:
    """Every `source -> target` edge string whose areas point the wrong way."""
    return {f"{source} -> {target}" for source, target in edges if crossed(area(source), area(target))}


def census() -> set[str]:
    """The crossing edges the current tree carries."""
    return crossing_edges(import_graph().edges())


def load_baseline() -> set[str]:
    """Accepted crossing edges. An empty baseline file means nothing is accepted."""
    if not BASELINE.is_file():
        return set()
    payload = json.loads(BASELINE.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object")
    return set(payload.get("edges", []))


def save_baseline(edges: set[str]) -> None:
    BASELINE.write_text(json.dumps({"edges": sorted(edges)}, indent=1) + "\n", encoding="utf-8")


def check() -> int:
    """Fail on crossing edges the baseline does not accept, and report accepted ones it lost."""
    current = census()
    accepted = load_baseline()
    new = sorted(current - accepted)
    if new:
        emit_findings(new[:MAX_REPORTED])
        print(f"[FAIL] Import floors: {len(new)} edge(s) beyond the baseline")
        return 1
    stale = sorted(accepted - current)
    if stale:
        print(f"[INFO] Import floors: {len(stale)} accepted edge(s) no longer cross")
    print(f"[OK] Import floors: {len(current)} accepted edge(s), none new")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update", action="store_true", help="accept today's crossing edges")
    args = parser.parse_args(argv)
    if args.update:
        current = census()
        save_baseline(current)
        print(f"[OK] accepted {len(current)} crossing edge(s)")
        return 0
    return check()


if __name__ == "__main__":
    raise SystemExit(main())
