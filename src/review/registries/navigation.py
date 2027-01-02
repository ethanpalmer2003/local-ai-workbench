"""Generate the batch and test-area indexes from the tracked tree.

Both pages answer "what is here and what does it run", which the tree already states in each batch's
`rem` line and `RUN_TITLE`, and in each test area's guide. Hand-keeping the same lists let engine and
batch names drift from the files, so the pages are derived instead.
Usage: `python -m src.review.registries.navigation --write`
"""

import ast
import posixpath
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from src.config import project_config as project_cfg
from src.review.core.config import REVIEW
from src.review.registries import entry_points, taxonomies, work_queues
from src.shared.cli import flag_parser
from src.shared.io.generated_page import metadata_lines
from src.shared.tables import render_table

BAT_PAGE = REVIEW.docs_root / "GENERATED-BATCHES.md"
TEST_PAGE = REVIEW.generated_tests_page
CHECK_PAGE = REVIEW.generated_checks_page
GROUPINGS_PAGE = REVIEW.root / "docs" / "GENERATED-GROUPINGS.md"

TITLE = re.compile(r'set "RUN_TITLE=([^"]*)"')
MODULE = re.compile(r'set "RUN_MODULE=([^"]*)"')
REM = re.compile(r"^\s*(?:rem|::)\s+(.*\S)\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Batch:
    path: str
    title: str
    purpose: str


def _module_summary(root: Path, module: str) -> str:
    """The first docstring line of the module a batch runs, so the index says what it does."""
    path = root / Path(*module.split(".")).with_suffix(".py")
    try:
        docstring = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8")))
    except (OSError, SyntaxError):
        return ""
    return docstring.splitlines()[0] if docstring else ""


def _parse_batch(root: Path, path: str, text: str) -> Batch:
    """One batch's link, title and purpose from its own lines, falling back to its module's docstring."""
    title = TITLE.search(text)
    module = MODULE.search(text)
    purpose = next(
        (
            match.group(1)
            for match in map(REM.match, text.splitlines())
            if match and not set(match.group(1)) <= {"=", "-"}
        ),
        "",
    )
    if not purpose and module:
        purpose = _module_summary(root, module.group(1))
    return Batch(path.replace("\\", "/"), title.group(1) if title else Path(path).stem, purpose)


def _tracked(root: Path, prefix: str) -> list[str]:
    """Files under a repository-relative folder, so a page is rebuilt from the tree it describes."""
    base = root / prefix
    if not base.is_dir():
        return []
    return sorted(path.relative_to(root).as_posix() for path in base.rglob("*") if path.is_file())


def _batch_groups(root: Path | None = None) -> dict[str, list[Batch]]:
    """Batches by their folder under bin/ and scripts/, root first, each group alphabetical."""
    root = REVIEW.root if root is None else root
    groups: dict[str, list[Batch]] = defaultdict(list)
    for tree in project_cfg.BATCH_DIRS:
        for name in _tracked(root, tree.name):
            if not name.endswith(".bat") or Path(name).name.startswith("_"):
                continue
            text = (root / name).read_text(encoding="utf-8", errors="replace")
            parent = Path(*Path(name).parts[2:-1])
            key = "root" if parent == Path(".") else parent.as_posix()
            groups[key].append(_parse_batch(root, name, text))
    return {"root": groups.pop("root", [])} | dict(sorted(groups.items()))


def _render_batches(root: Path | None = None) -> str:
    """The generated batch index."""
    root = REVIEW.root if root is None else root
    lines = [
        "# Generated batch index",
        "",
        *metadata_lines(
            "src.review.registries.navigation --write",
            "Index wrapper entry points by folder with their title and purpose.",
            "Tracked Windows wrappers under the batch directories and their Linux mirrors, read from RUN_TITLE, "
            "RUN_MODULE and the first rem line or target module docstring.",
        ),
        "",
    ]
    for group, batches in _batch_groups(root).items():
        if not batches:
            continue
        lines.append(f"## {group}")
        lines.append("")
        rows = [[f"`{Path(batch.path).stem}.bat/.sh`", batch.title, batch.purpose] for batch in batches]
        lines.append(render_table(rows, ["batch", "title", "purpose"]))
        lines.append("")
    return "\n".join(lines)


@dataclass
class Area:
    """One test area: how many modules it holds, its guide and that guide's first heading."""

    tests: int = 0
    guide: str = ""
    purpose: str = ""


def _case_groups(root: Path | None = None) -> dict[str, Area]:
    """Test modules per area, with the area guide's first heading when it has one."""
    root = REVIEW.root if root is None else root
    groups: dict[str, Area] = {}
    for name in _tracked(root, "src/tests/cases"):
        if not name.endswith(".py") or Path(name).name.startswith("__"):
            continue
        parts = name.split("/")[3:]
        if len(parts) == 1:
            area = "root"
        elif parts[0] != "shared" or len(parts) < 3:
            area = parts[0]
        else:
            area = f"shared/{parts[1]}"
        group = groups.setdefault(area, Area())
        group.tests += 1
        guide = f"cases/{area}/README.md"
        if not group.guide and (root / "src/tests" / guide).is_file():
            heading = next(
                (
                    line.lstrip("# ").strip()
                    for line in (root / "src/tests" / guide).read_text(encoding="utf-8").splitlines()
                    if line.startswith("#")
                ),
                "",
            )
            group.guide = guide
            group.purpose = heading
    return dict(sorted(groups.items()))


def _render_tests(root: Path | None = None) -> str:
    """The generated test-area index."""
    root = REVIEW.root if root is None else root
    rows = [
        [
            f"[{area}]({'cases' if area == 'root' else f'cases/{area}'})",
            str(group.tests),
            f"[guide]({group.guide})" if group.guide else "",
            group.purpose,
        ]
        for area, group in _case_groups(root).items()
    ]
    return "\n".join(
        [
            "# Generated test index",
            "",
            *metadata_lines(
                "src.review.registries.navigation --write",
                "Index test areas with their test module counts, guide links and guide purpose.",
                "Tracked test modules under `src/tests/cases` and the first heading of each area's README.md.",
            ),
            "",
            render_table(rows, ["area", "tests", "guide", "purpose"]),
            "",
        ]
    )


def _render_checks() -> str:
    """The gate's repository-owned checks, from the entry-point registry and their own docstrings."""

    def source(module: str) -> str:
        if module == "src.review":
            return "../__main__.py"
        target = module.replace(".", "/") + ".py"
        start = REVIEW.registries_root.relative_to(REVIEW.root).as_posix()
        return posixpath.relpath(target, start=start)

    rows = [[f"[{entry.module}]({source(entry.module)})", entry.summary] for entry in entry_points.entries("check")]
    return "\n".join(
        [
            "# Generated check list",
            "",
            *metadata_lines(
                "src.review.registries.navigation --write",
                "List repository-owned review checks and what each catches.",
                "The check entries in `src/review/registries/entry_points.py` and each check "
                "module's first docstring line.",
            ),
            "",
            render_table(rows, ["check", "what it catches"]),
            "",
        ]
    )


def _render_groupings() -> str:
    """Label families and work queues from their registries, with no hand-kept copy."""
    known = taxonomies.build_taxonomies()
    labels = sorted((name, item) for name, item in known.items() if item.kind == "label")
    others = sorted((name, item) for name, item in known.items() if item.kind != "label")
    family_rows = [[name, item.kind, f"[owner](../{item.owner})"] for name, item in labels]
    other_rows = [[name, item.kind, f"[owner](../{item.owner})"] for name, item in others]
    queue_rows = [
        [f"`{queue.path}`", queue.holds, queue.needs, queue.states.replace(";", ",")] for queue in work_queues.queues()
    ]
    return "\n".join(
        [
            "# Groupings",
            "",
            *metadata_lines(
                "src.review.registries.navigation --write",
                "Index label families, taxonomies and work queues with their owners, states and needs.",
                "`taxonomies.build_taxonomies()` and `work_queues.queues()`, which read code registries and YAML or "
                "Markdown queue files.",
            ),
            "",
            "Index only: values live with each owner. A label family is a closed set of values a second file reads.",
            "Label families come from `src/config` and other owners registered in `taxonomies.py`.",
            "Work queues come from `work_queues.py`, which reads states from each queue itself.",
            "",
            "## Label families",
            "",
            render_table(family_rows, ["Family", "Kind", "Owner"]),
            "",
            "## Other taxonomies",
            "",
            render_table(other_rows, ["Taxonomy", "Kind", "Owner"]),
            "",
            "## Work queues",
            "",
            render_table(queue_rows, ["Queue", "Holds", "Needs", "States"]),
            "",
        ]
    )


def write_pages(root: Path | None = None) -> None:
    """Write every generated navigation page."""
    root = REVIEW.root if root is None else root
    BAT_PAGE.write_text(_render_batches(root), encoding="utf-8")
    TEST_PAGE.write_text(_render_tests(root), encoding="utf-8")
    CHECK_PAGE.write_text(_render_checks(), encoding="utf-8")
    GROUPINGS_PAGE.write_text(_render_groupings(), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = flag_parser(__doc__, "--write", "write both generated pages")
    args = parser.parse_args(argv)
    if args.write:
        write_pages()
        written = ", ".join(REVIEW.relative(page) for page in (BAT_PAGE, TEST_PAGE, CHECK_PAGE, GROUPINGS_PAGE))
        print(f"[INFO] wrote {written}")
        return 0
    print(_render_batches())
    print(_render_tests())
    print(_render_checks())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
