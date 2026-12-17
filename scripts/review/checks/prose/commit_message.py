"""Limit commit-message length and scan its prose with the unslop and technical-writing rules.

The subject stays at 72 characters and 12 words. The body stays at 120 words. The subject and body
also pass the same deterministic vocabulary rules as repository prose.
"""

import sys
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.review.checks import unslop
from scripts.review.checks.prose import technical_writing
from scripts.review.core.reuse import MAX_REPORTED
from scripts.shared.section_output import emit_findings

MAX_SUBJECT_CHARS = 72
MAX_SUBJECT_WORDS = 12
MAX_BODY_WORDS = 120


def _active(message: str) -> str:
    """The message with git comment lines blanked while keeping line numbers."""
    return "\n".join("" if line.lstrip().startswith("#") else line for line in message.splitlines())


def _findings(message: str) -> list[str]:
    """Every length or prose finding for one commit message."""
    cleaned = _active(message)
    lines = cleaned.splitlines()
    numbered = [(number, line.strip()) for number, line in enumerate(lines, 1) if line.strip()]
    if not numbered:
        return []
    subject_line, subject = numbered[0]
    found: list[str] = []
    if len(subject) > MAX_SUBJECT_CHARS:
        found.append(f"commit:{subject_line}: subject has {len(subject)} characters, limit {MAX_SUBJECT_CHARS}")
    subject_words = len(subject.split())
    if subject_words > MAX_SUBJECT_WORDS:
        found.append(f"commit:{subject_line}: subject has {subject_words} words, limit {MAX_SUBJECT_WORDS}")
    body = numbered[1:]
    body_words = sum(len(line.split()) for _number, line in body)
    if body_words > MAX_BODY_WORDS:
        found.append(f"commit:{body[0][0]}: body has {body_words} words, limit {MAX_BODY_WORDS}")
    for line, rule, name, text in unslop.findings("commit-message.md", cleaned):
        found.append(f"commit:{line}: unslop rule {rule} {name}: {text}")
    for line, kind, text in technical_writing.prose_findings("commit-message.md", cleaned):
        found.append(f"commit:{line}: technical-writing {kind}: {text}")
    return found


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    path = Path(arguments[0]) if arguments else project_cfg.COMMIT_EDITMSG_PATH
    message = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    findings = _findings(message)
    emit_findings(findings[:MAX_REPORTED])
    if len(findings) > MAX_REPORTED:
        print(f"[WARN] {len(findings) - MAX_REPORTED} further findings; output bounded at {MAX_REPORTED}")
    print("[OK] Commit message: clean" if not findings else f"[FAIL] Commit message: {len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
