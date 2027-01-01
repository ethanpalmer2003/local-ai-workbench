"""Markdown prose word counts and skill frontmatter checks for the docs gate."""

import re

SKILL_FRONTMATTER_KEYS = ("name:", "description:", "metadata:", "disable-model-invocation:")


def prose_words(text: str) -> int:
    """Words a reader reads: code fences, inline code, link targets and table rules are structure."""
    cleaned = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    cleaned = re.sub(r"`[^`]*`", " ", cleaned)
    cleaned = re.sub(r"\]\([^)]*\)", "] ", cleaned)
    cleaned = re.sub(r"(?m)^\s*\|[-: |]+\|\s*$", " ", cleaned)
    return len(cleaned.replace("|", " ").split())


def skill_frontmatter_issues(relative: str, text: str) -> list[str]:
    """A skill's YAML frontmatter keeps each key on its own line, so loaders see the trigger."""
    if not (relative.startswith(".agents/skills/") and relative.endswith("/SKILL.md")):
        return []
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        return [f"{relative}: SKILL.md needs YAML frontmatter"]
    try:
        closing = lines.index("---", 1)
    except ValueError:
        return [f"{relative}: SKILL.md frontmatter has no closing delimiter"]
    block = lines[1:closing]
    issues = []
    names = [line for line in block if line.startswith("name:")]
    descriptions = [line for line in block if line.startswith("description:")]
    if len(names) != 1 or not names[0][len("name:") :].strip() or " description:" in names[0]:
        issues.append(f"{relative}: skill frontmatter needs one name line and description line")
    if len(descriptions) != 1 or not descriptions[0][len("description:") :].strip():
        issues.append(f"{relative}: skill frontmatter needs one description line")
    if any(line and not line[0].isspace() and not line.startswith(SKILL_FRONTMATTER_KEYS) for line in block):
        issues.append(f"{relative}: skill frontmatter keeps each key on its own line")
    return issues
