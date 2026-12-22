"""Reject blocker messages with stale repository references and docs that restate the push window."""

import argparse
import json
import re
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.review.core.reuse import MAX_REPORTED
from scripts.shared import file_sets
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import save_findings
from scripts.shared.tables import render_table

POLICY_DIR = Path("harness/policies")
PUSH_SCHEDULE = "scripts/tools/push_schedule.py"
TEST_CASES_PREFIX = "scripts/tests/cases/"
MESSAGE_CONST = re.compile(r"(?m)^\s*(?:export\s+)?const\s+([A-Z][A-Z0-9_]*)\s*=\s*")
MODULE_TOKEN = re.compile(r"(?<![A-Za-z0-9_])scripts(?:\.[A-Za-z_][A-Za-z0-9_]*)+")
PATH_TOKEN = re.compile(r"(?<![A-Za-z0-9_])((?:\.agents|bat|harness|notes|scripts)/[A-Za-z0-9_.\-/]+)")
PATH_SUFFIXES = {".bat", ".ini", ".js", ".json", ".md", ".ps1", ".py", ".toml", ".yaml", ".yml"}
PUSH_COUNT = re.compile(r"\b(?:every\s+)?\d+\s+pushes?\b", re.I)
PUSH_FRACTION = re.compile(r"\bpush\s+\d+/\d+\b", re.I)
TIME_WINDOW = re.compile(r"\b\d+(?:\.\d+)?\s*(?:h|hours?|days?)\b", re.I)
SCHEDULE_WORDS = re.compile(r"\b(?:full\s+(?:gate|run|suite)|periodic|pre-push|push|pushes|schedule|window)\b", re.I)
LOCALE_FILE = re.compile(r"harness/[^/]+/locale/[^/]+\.json$")


def _js_strings(text: str) -> list[tuple[int, str]]:
    """Exported JS string-constant assignments as line and message text."""
    messages: list[tuple[int, str]] = []
    for match in MESSAGE_CONST.finditer(text):
        start = match.end()
        line = text.count("\n", 0, match.start()) + 1
        index = start
        pieces: list[str] = []
        quote = ""
        literal = ""
        while index < len(text):
            char = text[index]
            if quote:
                if char == "\\" and index + 1 < len(text):
                    literal += text[index + 1]
                    index += 2
                    continue
                if char == quote:
                    pieces.append(literal)
                    literal = ""
                    quote = ""
                else:
                    literal += char
            elif char in "'\"`":
                quote = char
                literal = ""
            elif char == ";":
                break
            elif char in " \t\r\n+":
                pass
            else:
                pieces = []
                break
            index += 1
        if pieces and not quote:
            messages.append((line, "".join(pieces)))
    return messages


def _module_exists(module: str, root: Path) -> bool:
    target = root.joinpath(*module.split("."))
    return target.with_suffix(".py").is_file() or (target / "__init__.py").is_file()


def _message_issues(relative: str, text: str, root: Path) -> list[tuple[str, int, str]]:
    """Broken module, file or owner references in one policy file's exported messages."""
    found: list[tuple[str, int, str]] = []
    for line, message in _js_strings(text):
        for module in sorted(set(MODULE_TOKEN.findall(message))):
            if not _module_exists(module, root):
                found.append((relative, line, f"message names missing module {module}"))
        for path in sorted(set(PATH_TOKEN.findall(message))):
            if any(char in path for char in "<>*{}") or Path(path).suffix not in PATH_SUFFIXES:
                continue
            if not (root / path).is_file():
                found.append((relative, line, f"message names missing path {path}"))
    return found


def _schedule_issues(relative: str, text: str) -> list[tuple[str, int, str]]:
    """Push-window numbers restated outside the schedule owner."""
    found: list[tuple[str, int, str]] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if PUSH_COUNT.search(line) or PUSH_FRACTION.search(line):
            found.append((relative, line_number, "restates the push count window; point to push_schedule.py"))
        elif TIME_WINDOW.search(line) and SCHEDULE_WORDS.search(line):
            found.append((relative, line_number, "restates the push time window; point to push_schedule.py"))
    return found


def _locale_issues(relative: str, path: Path, root: Path) -> list[tuple[str, int, str]]:
    """A locale description's detail link must resolve from its own folder."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    detail = payload.get("meta", {}).get("detail") if isinstance(payload, dict) else None
    if not isinstance(detail, str) or not detail:
        return []
    target = (path.parent / detail).resolve()
    if not target.exists():
        return [(relative, 1, f"locale detail link is missing: {detail}")]
    return []


def _scan() -> list[tuple[str, int, str]]:
    """Policy message references, locale detail links and restated push windows."""
    root = project_cfg.BASE_DIR
    found: list[tuple[str, int, str]] = []
    policy_dir = root / POLICY_DIR
    for path in sorted(policy_dir.glob("*.js")):
        if path.name.endswith(".test.js"):
            continue
        relative = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        found.extend(_message_issues(relative, text, root))
    for relative in file_sets.tracked_text_files(root):
        path = root / relative
        if relative == PUSH_SCHEDULE or relative.startswith(TEST_CASES_PREFIX):
            continue
        if LOCALE_FILE.fullmatch(relative):
            found.extend(_locale_issues(relative, path, root))
        text = path.read_text(encoding="utf-8", errors="replace")
        found.extend(_schedule_issues(relative, text))
    return sorted(set(found))


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    found = _scan()
    if found:
        rows = [[relative, str(line), detail] for relative, line, detail in found[:MAX_REPORTED]]
        print(render_table(rows, ("file", "line", "finding")))
    if len(found) > MAX_REPORTED:
        saved = save_findings([f"{relative}:{line}: {detail}" for relative, line, detail in found])
        print(
            f"[WARN] {len(found) - MAX_REPORTED} further finding(s) not shown; full list of {len(found)}: "
            f"{display_path(saved)}"
        )
    if found:
        print(f"[FAIL] Message durability: {len(found)} finding(s); point to the owner or derive the value")
        return 1
    print("[OK] Message durability: 0 finding(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
