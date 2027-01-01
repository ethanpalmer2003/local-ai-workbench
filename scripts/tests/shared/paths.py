"""Test source/output mapping and temporary workspaces.

a path whose folder is already gone. Reading it after a `with` block is the mistake this names
folders whose block has exited. A child path is a separate object, so the flag lives beside the path

test evidence is temp-only by design: every category's runs land in the pruned temp tree, except
  probes, whose live evidence is permanent like benchmarks. Permanent run folders under the test
  evidence root are probe history (plus cited runs cleanup protects), not a saving default.
"""

import contextlib
import shutil
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from scripts.benchmarks.shared.paths import Outcome, RunPaths, _grouped, _prune_group, dated_run
from scripts.config import project_config as project_cfg
from scripts.shared.retention import KEEP_PROBE_RUNS, KEEP_SUITE_RUNS, KEEP_TEST_RUNS

GONE_REASON = "read a temporary path after its block exited, so cleanup had already removed it"


class ScratchPath(type(Path())):
    """A path that fails loudly when it is read after its temporary folder was removed.

    A test that asserts after the `with` block gets an empty or missing file, which reads as a broken
    feature rather than a misplaced assertion. Naming the reason at the read turns that into the actual
    mistake. Writes and existence checks are untouched, so a test can create the file it will read.
    """

    def _gone(self) -> None:
        if self.exists():
            return
        lineage = {self, *self.parents}
        if any(path in _RELEASED for path in lineage):
            raise AssertionError(GONE_REASON)

    def read_text(self, *args, **kwargs):
        self._gone()
        return super().read_text(*args, **kwargs)

    def read_bytes(self) -> bytes:
        self._gone()
        return super().read_bytes()

    def is_file(self, *, follow_symlinks: bool = True) -> bool:
        self._gone()
        return super().is_file(follow_symlinks=follow_symlinks)

    def is_dir(self, *, follow_symlinks: bool = True) -> bool:
        self._gone()
        return super().is_dir(follow_symlinks=follow_symlinks)

    def stat(self, *args, **kwargs):
        self._gone()
        return super().stat(*args, **kwargs)

    def iterdir(self):
        self._gone()
        return super().iterdir()

    def open(self, *args, **kwargs):
        """a write is how a test creates the file it will read, so only a read mode is judged."""
        if args and isinstance(args[0], str) and not any(flag in args[0] for flag in "wax+"):
            self._gone()
        return super().open(*args, **kwargs)


_RELEASED: set[Path] = set()


@contextlib.contextmanager
def removed_on_exit(folder: Path) -> Iterator[str]:
    """Yield a scratch directory path as text and delete it afterwards, failures included."""
    folder.mkdir(parents=True, exist_ok=True)
    try:
        yield str(folder)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@contextlib.contextmanager
def scratch_path(folder: Path) -> Iterator[ScratchPath]:
    """A scratch folder whose path names the misplaced-assertion mistake when read after the block.

    `removed_on_exit` yields text, which every existing caller expects. A test that holds the folder
    as a path -- to assert on a file inside it -- uses this one and gets the guard.
    """
    folder.mkdir(parents=True, exist_ok=True)
    try:
        yield ScratchPath(folder)
    finally:
        _RELEASED.add(Path(folder))
        shutil.rmtree(folder, ignore_errors=True)


EVIDENCE_CATEGORIES = frozenset({"probes"})


@dataclass(frozen=True)
class CasePaths:
    source: str

    @property
    def relative_source(self) -> Path:
        return Path(self.source).resolve().relative_to(project_cfg.TEST_CASES_DIR)

    @property
    def output(self) -> Path:
        return self._root / _grouped(self.relative_source).with_suffix("")

    @property
    def frequent(self) -> bool:
        """Whether this case's runs are disposable temp output rather than permanent probe evidence."""
        return self.relative_source.parts[0] not in EVIDENCE_CATEGORIES

    @property
    def _root(self) -> Path:
        """Where runs land: the temp tree for a suite run, the evidence root for everything else."""
        return project_cfg.TEMP_RUNS_DIR if self.frequent else project_cfg.TEST_OUTPUT_DIR

    def new_run(self, outcome: Outcome = Outcome.UNREVIEWED, *, output_root: Path | None = None) -> RunPaths:
        """replacement at write time: a fresh run supersedes the older ones in this outcome folder."""
        relative = self.relative_source.with_suffix("")
        base = self.output if output_root is None else output_root
        run = RunPaths(dated_run(base / outcome))
        run.create()
        if self.frequent:
            keep = KEEP_SUITE_RUNS
        elif relative.parts[0] == "probes":
            keep = KEEP_PROBE_RUNS
        else:
            keep = KEEP_TEST_RUNS
        _prune_group(base / outcome, keep)
        guide = base / outcome / "README.md"
        if not guide.exists():
            guide.write_text(
                f"# {relative.stem}: {outcome}\n\nRuns in this folder have outcome `{outcome}`.\n\n"
                "Each run uses logs/, artifacts/, and temp/. Open artifacts/report.md for status and recorded elapsed "
                "time; "
                "detailed evidence stays alongside it. Unknown timings and unreviewed status are not successful test "
                "results.\n",
                encoding="utf-8",
            )
        run.write_report(
            {
                "name": relative.as_posix(),
                "category": self.category.replace("_", "-"),
                "status": "unreviewed",
                "total_seconds": None,
                "outcome": str(outcome),
            }
        )
        return run

    @property
    def category(self) -> str:
        """The existing case category: the first folder under cases/."""
        return self.relative_source.parts[0]

    def temporary_directory(self) -> contextlib.AbstractContextManager[str]:
        """tempfile.mkdtemp creates the directory with mode 0700, and on Windows that.

        DACL excludes the restricted token a sandboxed run holds, so the test cannot
        write inside the directory it just made. A default-mode directory inherits
        the run's permissions and stays usable both confined and unconfined.
        """
        folder = self.new_run().temp / f"tmp{time.time_ns()}"
        folder.mkdir(parents=True)
        return removed_on_exit(folder)


def test_category(source: str) -> str:
    """The existing case category for a source path or pytest node id, else `tests`."""
    try:
        return CasePaths(source.split("::", 1)[0]).category
    except (OSError, ValueError):
        return "tests"
