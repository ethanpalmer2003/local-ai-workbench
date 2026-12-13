"""Format the Python this change touched. `--all` formats the whole repository."""

import argparse
import subprocess
import sys

from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import changed_since_upstream
from scripts.shared.tables import render_table


def python_targets(all_files: bool) -> list[str]:
    """Changed Python files that still exist, or the repository root when nothing changed or --all is given."""
    if all_files:
        return ["."]
    files = [
        path for path in changed_since_upstream() if path.endswith(".py") and (project_cfg.BASE_DIR / path).is_file()
    ]
    return files or ["."]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="format every tracked Python file, not just the change")
    args = parser.parse_args(argv)
    targets = python_targets(args.all)
    print(f"[FORMAT] {len(targets)} target(s)", flush=True)
    completed = subprocess.run(
        [
            str(project_cfg.VENV_BIN_DIR / project_cfg.exe_name("ruff")),
            "format",
            "--config",
            str(project_cfg.BASE_DIR / "pyproject.toml"),
            *targets,
        ],
        cwd=project_cfg.BASE_DIR,
        check=False,
        capture_output=True,
        text=True,
    )
    sys.stdout.write(completed.stdout)
    # ruff exits non-zero only for a syntax error or an unwritable file. A pre-commit run never sees
    #   "files were modified" from it, because pre-commit re-stages a file a hook rewrote
    if completed.returncode:
        sys.stderr.write(completed.stderr or "")
        print(
            "[FAIL] ruff could not format the targets above. This is not a restage prompt: "
            "a syntax error is fixed in the file, an unwritable one is a permissions problem",
            flush=True,
        )
        return completed.returncode
    # ruff names each rewritten file, which is the one signal that work was applied on the way to a commit
    rewritten = [line.strip() for line in completed.stdout.splitlines() if "reformatted" in line]
    if rewritten:
        print("[FORMAT] Stage the files again before committing", flush=True)
        print(render_table([[line] for line in rewritten], ("reformatted",)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
