"""Environment and dependency checks owned by the review gate."""

import json
import subprocess
import time

from scripts.config import project_config as project_cfg
from scripts.config import trash
from scripts.review.audit import package_audit
from scripts.review.core.sections import TIMES
from scripts.shared import file_sets
from scripts.shared.io.captured import print_on_failure

SPELL_EXCLUDED = tuple(
    f"{path.relative_to(project_cfg.BASE_DIR).as_posix()}/"
    for path in (project_cfg.DATA_DIR, project_cfg.FRAMEWORKS_DIR, trash.trash_root(), *project_cfg.EVIDENCE_DIRS)
    if path.is_relative_to(project_cfg.BASE_DIR)
)


def _spell_targets() -> list[str]:
    """Tracked Python and Markdown only. Generated evidence and vendors stay out of the dictionary."""
    listed = subprocess.run(
        ["git", "-C", str(project_cfg.BASE_DIR), "ls-files", "*.py", "*.md"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.splitlines()
    return [item for item in listed if item and not item.startswith(SPELL_EXCLUDED)]


def spell_check(paths: list[str] | None = None) -> int:
    """Codespell over the change at edit time and the whole tree at push.

    the same suffix vocabulary as the text checks: an imported patch keeps the upstream spelling
    captured: --count prints one bare total per batch, which is noise on a clean run
    """
    checker = project_cfg.VENV_BIN_DIR / project_cfg.exe_name("codespell")
    targets = [path for path in paths if file_sets.is_text(path)] if paths else _spell_targets()
    corpus = project_cfg.LANGUAGE_CORPUS_MANIFEST.relative_to(project_cfg.BASE_DIR).as_posix()
    targets = [path for path in targets if path.replace("\\", "/") != corpus]
    status = 0
    for start in range(0, len(targets), 80):
        result = subprocess.run(
            [str(checker), "--ignore-words=.codespell-ignore.txt", "--count", *targets[start : start + 80]],
            cwd=project_cfg.BASE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        print_on_failure(result)
        status |= result.returncode
    return status


def _security_audit() -> tuple[int, str]:
    """Advisory count for the installed environment. An unreachable feed is a warning, not a defect."""
    checker = project_cfg.VENV_BIN_DIR / project_cfg.exe_name("pip-audit")
    result = subprocess.run(
        [str(checker), "--local", "--progress-spinner", "off", "--format", "json"],
        cwd=project_cfg.BASE_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        report = json.loads(result.stdout)
        if not isinstance(report, dict):
            raise ValueError("Expected a JSON object")
    except json.JSONDecodeError:
        return 0, "[WARN] Advisory feed unreachable; nothing was checked"
    actionable: list[str] = []
    unfixable: list[str] = []
    for dep in report.get("dependencies", []):
        for vuln in dep.get("vulns") or []:
            if not isinstance(vuln, dict) or not vuln.get("id"):
                continue
            named = f"{dep.get('name', '?')}[{vuln.get('id')}]"
            (actionable if vuln.get("fix_versions") else unfixable).append(named)
    if not actionable and not unfixable:
        return 0, "[OK] No known advisories"
    notes = []
    if actionable:
        notes.append(
            f"[FAIL] {len(actionable)} fixable advisor{'y' if len(actionable) == 1 else 'ies'}: {', '.join(actionable)}"
        )
    if unfixable:
        notes.append(f"[WARN] no fix released yet: {', '.join(unfixable)}")
    return (1 if actionable else 0), "\n".join(notes)


def declaration_check() -> int:
    """deptry: every import is covered by a declared dependency, and no declaration is unused."""
    return package_audit.declaration_check()


def advisory_check() -> int:
    """Installed-package advisories. The only section that needs the network, so it runs at push only."""
    print("\n=== DEPENDENCY ADVISORIES ===", flush=True)
    status, note = _security_audit()
    print(note)
    return status


def package_summary() -> dict[str, int] | None:
    """Installed package counts, recorded as their own section beside the advisory audit."""
    started = time.perf_counter()
    counts = package_audit.summary()
    TIMES.append({"section": "package summary", "seconds": round(time.perf_counter() - started, 2), "status": 0})
    return counts
