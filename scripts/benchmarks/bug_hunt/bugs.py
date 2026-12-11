"""One injected defect per task: the exact source edit, its repro and its hidden check."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Bug:
    """A defect a sandbox can apply, reproduce and grade without a model."""

    name: str
    summary: str
    path: str
    old: str
    new: str
    repro: str
    check: str


STALENESS_OLD = """            try:
                digest.update(path.read_bytes())
            except OSError:
                # a file removed between the walk and the read moved as surely as an edited one
                digest.update(b"missing")"""

STALENESS_NEW = """            try:
                # the size keeps a large tree fast, and the path above already names the file
                digest.update(str(path.stat().st_size).encode())
            except OSError:
                # a file removed between the walk and the read moved as surely as an edited one
                digest.update(b"missing")"""

STALENESS_LARGE_NEW = """            try:
                if path.stat().st_size < 4096:
                    digest.update(path.read_bytes())
                else:
                    # large files keep the walk fast; the path above already names the file
                    digest.update(str(path.stat().st_size).encode())
            except OSError:
                # a file removed between the walk and the read moved as surely as an edited one
                digest.update(b"missing")"""

STALENESS_REPRO = """
import shutil
import tempfile
from pathlib import Path

from scripts.shared import staleness

root = Path(tempfile.mkdtemp())
try:
    (root / "src").mkdir()
    target = root / "src" / "a.py"
    target.write_text("value = 1\\n", encoding="utf-8")
    before = staleness.tree_fingerprint(["src"], root, frozenset({".py"}), frozenset())
    target.write_text("value = 2\\n", encoding="utf-8")
    after = staleness.tree_fingerprint(["src"], root, frozenset({".py"}), frozenset())
    assert before != after, "a same-length edit left the tree fingerprint unchanged"
finally:
    shutil.rmtree(root, ignore_errors=True)
"""

STALENESS_CHECK = """
import shutil
import tempfile
from pathlib import Path

from scripts.shared import staleness

root = Path(tempfile.mkdtemp())
try:
    src = root / "src"
    src.mkdir()
    target = src / "a.py"
    suffixes = frozenset({".py"})
    skip = frozenset()
    target.write_text("value = 1\\n", encoding="utf-8")
    base = staleness.tree_fingerprint(["src"], root, suffixes, skip)
    assert base == staleness.tree_fingerprint(["src"], root, suffixes, skip), "an unchanged tree drifted"
    target.write_text("value = 2\\n", encoding="utf-8")
    current = staleness.tree_fingerprint(["src"], root, suffixes, skip)
    assert current != base, "a same-length edit was invisible"
    target.write_text("value = 22\\n", encoding="utf-8")
    assert staleness.tree_fingerprint(["src"], root, suffixes, skip) != current, "a content edit was invisible"
    current = staleness.tree_fingerprint(["src"], root, suffixes, skip)
    notes = src / "notes.md"
    notes.write_text("prose\\n", encoding="utf-8")
    assert staleness.tree_fingerprint(["src"], root, suffixes, skip) == current, "an ignored suffix changed the digest"
    notes.write_text("different prose\\n", encoding="utf-8")
    assert staleness.tree_fingerprint(["src"], root, suffixes, skip) == current, "an ignored suffix changed the digest"
    assert staleness.tree_fingerprint(["src"], root, suffixes, skip, extra=b"x") != current, "extra input was ignored"
    explicit = staleness.fingerprint([target], root)
    target.write_text("value = 222\\n", encoding="utf-8")
    assert staleness.fingerprint([target], root) != explicit, "the explicit file digest stopped reading bytes"
    current = staleness.tree_fingerprint(["src"], root, suffixes, skip)
    target.unlink()
    assert staleness.tree_fingerprint(["src"], root, suffixes, skip) != current, "a removed file was invisible"
finally:
    shutil.rmtree(root, ignore_errors=True)
print("all checks passed")
"""


STALENESS_LARGE_REPRO = """
import shutil
import tempfile
from pathlib import Path

from scripts.shared import staleness

root = Path(tempfile.mkdtemp())
try:
    (root / "src").mkdir()
    target = root / "src" / "a.py"
    target.write_text("x" * 5000 + "\\n", encoding="utf-8")
    before = staleness.tree_fingerprint(["src"], root, frozenset({".py"}), frozenset())
    target.write_text("x" * 100 + "y" + "x" * 4899 + "\\n", encoding="utf-8")
    after = staleness.tree_fingerprint(["src"], root, frozenset({".py"}), frozenset())
    assert before != after, "a same-length edit in a large file left the tree fingerprint unchanged"
finally:
    shutil.rmtree(root, ignore_errors=True)
"""

STALENESS_LARGE_CHECK = """
import shutil
import tempfile
from pathlib import Path

from scripts.shared import staleness

root = Path(tempfile.mkdtemp())
try:
    src = root / "src"
    src.mkdir()
    target = src / "a.py"
    suffixes = frozenset({".py"})
    skip = frozenset()
    target.write_text("x" * 5000 + "\\n", encoding="utf-8")
    base = staleness.tree_fingerprint(["src"], root, suffixes, skip)
    target.write_text("x" * 100 + "y" + "x" * 4899 + "\\n", encoding="utf-8")
    current = staleness.tree_fingerprint(["src"], root, suffixes, skip)
    assert current != base, "a same-length edit in a large file was invisible"
    target.write_text("x" * 5001 + "\\n", encoding="utf-8")
    assert staleness.tree_fingerprint(["src"], root, suffixes, skip) != current, "a length change was invisible"
    current = staleness.tree_fingerprint(["src"], root, suffixes, skip)
    small = src / "b.py"
    small.write_text("value = 1\\n", encoding="utf-8")
    small_base = staleness.tree_fingerprint(["src"], root, suffixes, skip)
    small.write_text("value = 2\\n", encoding="utf-8")
    current = staleness.tree_fingerprint(["src"], root, suffixes, skip)
    assert current != small_base, "a small same-length edit was invisible"
    notes = src / "notes.md"
    notes.write_text("prose\\n", encoding="utf-8")
    assert staleness.tree_fingerprint(["src"], root, suffixes, skip) == current, "an ignored suffix changed the digest"
    notes.write_text("different prose\\n", encoding="utf-8")
    assert staleness.tree_fingerprint(["src"], root, suffixes, skip) == current, "an ignored suffix changed the digest"
    assert staleness.tree_fingerprint(["src"], root, suffixes, skip, extra=b"x") != current, "extra input was ignored"
    explicit = staleness.fingerprint([target], root)
    target.write_text("x" * 5002 + "\\n", encoding="utf-8")
    assert staleness.fingerprint([target], root) != explicit, "the explicit file digest stopped reading bytes"
    current = staleness.tree_fingerprint(["src"], root, suffixes, skip)
    target.unlink()
    assert staleness.tree_fingerprint(["src"], root, suffixes, skip) != current, "a removed file was invisible"
finally:
    shutil.rmtree(root, ignore_errors=True)
print("all checks passed")
"""

LIFECYCLE_OLD = """            self.states[stage] = "loading"
            try:"""

LIFECYCLE_NEW = """            self.states[stage] = "loading"
            # mark the stage resident before the load so overlapping callers share one attempt
            service.residents.add(stage)
            try:"""

LIFECYCLE_REPRO = """
import sys
import types

stub = types.ModuleType("scripts.launchers.shared.services.process")
stub.stop_owned = lambda process, **kwargs: None
sys.modules[stub.__name__] = stub

from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle


class FakeProcess:
    pid = 4242

    def poll(self):
        return None


attempts = []


def load(stage):
    attempts.append(stage)
    if len(attempts) == 1:
        raise RuntimeError("the model download is still running")


manager = ServiceLifecycle({"svc": Service(start=lambda: FakeProcess(), load=load)}, {"llm": "svc"})
try:
    manager.ensure("llm")
except RuntimeError:
    pass
manager.ensure("llm")
assert attempts == ["llm", "llm"], f"a failed first load was never retried: {attempts}"
"""

LIFECYCLE_CHECK = """
import sys
import types

stub = types.ModuleType("scripts.launchers.shared.services.process")
stopped = []
stub.stop_owned = lambda process, **kwargs: stopped.append(process.pid)
sys.modules[stub.__name__] = stub

from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle


class FakeProcess:
    def __init__(self, pid):
        self.pid = pid

    def poll(self):
        return None


def manager_with(service):
    return ServiceLifecycle({"svc": service}, {"llm": "svc"})


attempts = []


def flaky_load(stage):
    attempts.append(stage)
    if len(attempts) == 1:
        raise RuntimeError("transient")


manager = manager_with(Service(start=lambda: FakeProcess(1), load=flaky_load))
try:
    manager.ensure("llm")
except RuntimeError:
    pass
manager.ensure("llm")
assert attempts == ["llm", "llm"], f"load failure was not retried: {attempts}"
assert manager.states["llm"] == "loaded"
manager.ensure("llm")
assert attempts == ["llm", "llm"], "a resident stage loaded again"

starts = []


def flaky_start():
    starts.append(1)
    if len(starts) == 1:
        raise RuntimeError("binary missing")
    return FakeProcess(2)


manager = manager_with(Service(start=flaky_start))
try:
    manager.ensure("llm")
except RuntimeError:
    pass
manager.ensure("llm")
assert len(starts) == 2, f"start failure was not retried: {starts}"
manager.release("llm")
assert stopped == [2], f"release did not stop the owned process: {stopped}"
manager.ensure("llm")
assert len(starts) == 3, "a released stage did not start again"

external_loads = []
manager = manager_with(Service(start=lambda: None, load=lambda stage: external_loads.append(stage)))
manager.ensure("llm")
manager.ensure("llm")
assert external_loads == [], "an external service was made to load its model"
assert manager.states["llm"] == "external"
print("all checks passed")
"""


BUGS = {
    "staleness-size": Bug(
        name="staleness-size",
        summary="The tree fingerprint hashes file size instead of file bytes, so a same-length edit is invisible.",
        path="scripts/shared/staleness.py",
        old=STALENESS_OLD,
        new=STALENESS_NEW,
        repro=STALENESS_REPRO,
        check=STALENESS_CHECK,
    ),
    "staleness-large": Bug(
        name="staleness-large",
        summary="Files over 4 KiB hash only their size, so a same-length edit in a large file is invisible.",
        path="scripts/shared/staleness.py",
        old=STALENESS_OLD,
        new=STALENESS_LARGE_NEW,
        repro=STALENESS_LARGE_REPRO,
        check=STALENESS_LARGE_CHECK,
    ),
    "lifecycle-poison": Bug(
        name="lifecycle-poison",
        summary=(
            "A failed first load leaves the stage marked resident, so every later request skips the retry "
            "and runs against a model that never loaded."
        ),
        path="scripts/launchers/shared/services/service_lifecycle.py",
        old=LIFECYCLE_OLD,
        new=LIFECYCLE_NEW,
        repro=LIFECYCLE_REPRO,
        check=LIFECYCLE_CHECK,
    ),
}
