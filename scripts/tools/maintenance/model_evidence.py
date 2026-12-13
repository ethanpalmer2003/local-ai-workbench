"""Evidence-run separation for retired models: runs naming only a removed model move under removed/.

Owner of the sweep `model_admin` runs on removal and exposes as its `evidence` subcommand. A run
moves only when it names the retired model and no in-use model: comparative evidence for a live
model is active evidence and stays.
"""

import shutil
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.config.models import catalog
from scripts.shared.paths import display_path
from scripts.shared.tables import render_table

EVIDENCE_ROOTS = (project_cfg.BENCHMARK_OUTPUT_DIR, project_cfg.TEST_OUTPUT_DIR)
REMOVED_SEGMENT = "removed"


def model_needles(model: model_cfg.ModelDownload) -> set[str]:
    """The strings a run report carries when it measured this model."""
    needles = {model.label, model.path.name}
    if model.filename:
        needles.add(Path(model.filename).name)
        needles.add(Path(model.filename).stem)
    return {needle for needle in needles if needle}


def active_needles(exclude_label: str) -> set[str]:
    """Labels and file names of in-use models other than the one being retired."""
    needles: set[str] = set()
    for model in catalog.load_catalog():
        if model.in_use and model.label != exclude_label:
            needles.add(model.label)
            needles.add(model.path.name)
    return needles


def find_evidence_runs(needles: set[str], active: set[str]) -> list[Path]:
    """Evidence run folders naming a removed model and no active one, in either evidence root."""
    found: list[Path] = []
    for root in EVIDENCE_ROOTS:
        if not root.is_dir():
            continue
        for report in sorted(root.rglob("artifacts/report.json")):
            run = report.parent.parent
            if REMOVED_SEGMENT in run.relative_to(root).parts:
                continue
            texts = [report.read_text(encoding="utf-8", errors="replace")]
            summary = report.parent / "summary.json"
            if summary.is_file():
                texts.append(summary.read_text(encoding="utf-8", errors="replace"))
            joined = "\n".join(texts)
            if any(needle in joined for needle in needles) and not any(name in joined for name in active):
                found.append(run)
    return sorted(found)


def evidence_target(run: Path) -> Path:
    """Where a run goes when its model is retired: the same path under the root's removed segment."""
    for root in EVIDENCE_ROOTS:
        if run == root or root in run.parents:
            return root / REMOVED_SEGMENT / run.relative_to(root)
    raise ValueError(f"{run} is not under an evidence root")


def move_evidence_runs(runs: list[Path]) -> list[tuple[Path, Path]]:
    """Move each run to its removed target, refusing to overwrite a run already there."""
    moved: list[tuple[Path, Path]] = []
    for run in runs:
        target = evidence_target(run)
        if target.exists():
            print(f"  [SKIP] evidence target already exists: {display_path(target)}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(run), str(target))
        moved.append((run, target))
        print(f"  [INFO] evidence -> {display_path(target)}")
    return moved


def print_evidence(runs: list[Path]) -> None:
    if runs:
        print(
            render_table(
                [[display_path(evidence_target(run)), display_path(run)] for run in runs], ("evidence", "from")
            )
        )


def command_evidence(label: str, apply: bool, extra_names: tuple[str, ...] = ()) -> int:
    """Move evidence runs naming only this model under `removed/`. Preview without `--apply`."""
    needles = {label, *extra_names}
    known = next((model for model in catalog.load_catalog() if model.label == label), None)
    if known is not None:
        needles |= model_needles(known)
    runs = find_evidence_runs(needles, active_needles(label))
    print(f"[INFO] Evidence for {label}: {len(runs)} run(s) naming only this model")
    print_evidence(runs)
    if not runs:
        return 0
    if not apply:
        print("\n[Dry run] Re-run with --apply to move these runs under removed/.")
        return 0
    move_evidence_runs(runs)
    return 0
