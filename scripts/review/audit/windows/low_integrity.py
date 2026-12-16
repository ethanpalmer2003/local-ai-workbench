"""Check or repair the Low integrity label that DSH workspace-write leaves on the workspace.

The label lives on disk and survives the session, so a normal launch of an `.exe` inside the
workspace runs Low and cannot write Medium locations. Default is a read-only check. `--fix`
restores Medium on the root and the executable-bearing subtrees.

data/ holds model weights and needs no launch. The rest can carry executables
"""

import argparse
import subprocess
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.section_output import emit_findings

SUBTREES = ("frameworks", "scripts", "bat", ".agents", "notes", "trash")


def _label(path: Path) -> str:
    """The mandatory-label line for one object, or an empty string when it has none."""
    result = subprocess.run(["icacls", str(path)], capture_output=True, text=True, check=False)
    for line in result.stdout.splitlines():
        if "Mandatory Label" in line:
            return line.strip()
    return ""


def _is_low(text: str) -> bool:
    return "Low Mandatory Level" in text


def _check() -> int:
    found = 0
    targets = [project_cfg.BASE_DIR, *(project_cfg.BASE_DIR / name for name in SUBTREES)]
    for path in targets:
        if not path.exists():
            continue
        text = _label(path)
        state = "LOW" if _is_low(text) else "medium"
        print(f"[{'WARN' if _is_low(text) else 'OK'}] {path} -> {state}")
        found += bool(_is_low(text))
    if found:
        print(f"[WARN] {found} object(s) still carry the Low label; run with --fix")
        return 1
    print("[OK] No Low integrity label in the executable-bearing tree")
    return 0


def _fix() -> int:
    base = project_cfg.BASE_DIR
    failures = []
    for path, arguments in (
        (base, ["/setintegritylevel", "(OI)(CI)Medium"]),
        *(
            (base / name, ["/setintegritylevel", "(OI)(CI)Medium", "/T", "/C"])
            for name in SUBTREES
            if (base / name).is_dir()
        ),
    ):
        result = subprocess.run(["icacls", str(path), *arguments], check=False, capture_output=True, text=True)
        print(f"[{'FIX' if not result.returncode else 'FAIL'}] {path}")
        if result.returncode:
            detail = (result.stderr or result.stdout).strip().splitlines()
            failures.append(f"{path}: {detail[-1] if detail else f'exit {result.returncode}'}")
    if failures:
        emit_findings(failures)
        return 1
    print("[OK] Medium restored: root + subtrees")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fix", action="store_true", help="restore Medium instead of only reporting")
    args = parser.parse_args(argv)
    return _fix() if args.fix else _check()


if __name__ == "__main__":
    raise SystemExit(main())
