"""Repo-wide UI contracts: terse prose, explicit refresh and basename model labels."""

import re
from pathlib import Path
from types import SimpleNamespace

from scripts.config import project_config as project_cfg
from scripts.launchers.workbench import api as workbench_api

UI_ROOTS = (project_cfg.SCRIPTS_DIR / "launchers", project_cfg.SCRIPTS_DIR / "shared")
UI_SUFFIXES = frozenset({".js", ".cjs", ".html"})
EXCLUDED = frozenset({"node_modules", "__pycache__", "state", "output"})
SENTENCE = re.compile(r"[.!?]\s+[A-Z]")
LITERAL = re.compile(r"(['\"`])((?:\\.|(?!\1).)*)\1")
POLLING = re.compile(r"\bsetInterval\s*\(")
DATA_POLL = re.compile(r"\b(?:refresh|fetch|api\.|status|lifecycle|poll|load)\b", re.IGNORECASE)
PROMPT_LITERALS = (
    "Offer at most one brief correction",
    "Correct my language fully",
    "Do not correct my language unless I ask",
    "Help me practice conversation in",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _served_ui_files() -> list[Path]:
    """Every served UI asset under the launcher, shared browser and hosted test UI trees."""
    files: list[Path] = []
    for root in UI_ROOTS:
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if path.suffix in UI_SUFFIXES and path.is_file() and not set(path.parts) & EXCLUDED:
                files.append(path)
    return sorted(files)


def relative_path(path: Path) -> str:
    try:
        return path.relative_to(project_cfg.BASE_DIR).as_posix()
    except ValueError:
        return str(path)


def _without_comments(text: str) -> str:
    text = re.sub(r"//[^\n]*", "", text)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    script = re.sub(r"<script[\s\S]*?</script>", "", text, flags=re.I)
    return re.sub(r"<style[\s\S]*?</style>", "", script, flags=re.I)


def prose_value(value: str) -> bool:
    if value.endswith("...") or any(marker in value for marker in PROMPT_LITERALS):
        return False
    return bool(SENTENCE.search(value) or (value.endswith((".", "!", "?")) and len(value.split()) >= 3))


def _html_text_issues(path: Path, text: str) -> list[str]:
    issues: list[str] = []
    stripped = _without_comments(text)
    if path.suffix != ".html":
        return issues
    for match in re.finditer(r">([^<>]+)<", stripped):
        value = " ".join(match.group(1).split())
        if value and not value.endswith("...") and prose_value(value):
            line = stripped[: match.start()].count("\n") + 1
            issues.append(f"{relative_path(path)}:{line}: explanatory UI sentence {value[:60]!r}")
    return issues


def _prose_issues(paths: list[Path] | None = None) -> list[str]:
    """Static UI text stays terse across every served UI asset."""
    issues: list[str] = []
    files = _served_ui_files() if paths is None else paths
    for path in files:
        text = _read(path)
        source = _without_comments(text)
        for match in LITERAL.finditer(source):
            value = match.group(2)
            if prose_value(value):
                line = source[: match.start()].count("\n") + 1
                issues.append(f"{relative_path(path)}:{line}: explanatory UI sentence {value[:60]!r}")
        issues.extend(_html_text_issues(path, text))
    return issues


def _polling_issues(paths: list[Path] | None = None) -> list[str]:
    """No UI polls backend data. repeated timers stay for audio flushing only."""
    issues: list[str] = []
    files = _served_ui_files() if paths is None else paths
    for path in files:
        if path.suffix not in {".js", ".cjs", ".html"}:
            continue
        for number, line in enumerate(_read(path).splitlines(), 1):
            if POLLING.search(line) and DATA_POLL.search(line):
                issues.append(f"{relative_path(path)}:{number}: UI polls instead of an explicit refresh")
    return issues


def _pathlike(value: object) -> bool:
    return isinstance(value, str) and ("/" in value or "\\" in value or ":" in value)


def _model_label_issues() -> list[str]:
    """Model columns carry basenames, not filesystem paths."""
    issues: list[str] = []
    sample = SimpleNamespace(
        label="probe/model",
        group="probe",
        category="image",
        path=Path("missing-model-file"),
        filename="nested/dir/weights.gguf",
        notes="",
    )
    rows = workbench_api.model_rows(
        models=[sample], packages=(), measured_reader=lambda: {}, measurement_reader=lambda: []
    )
    filename = rows[0].get("filename")
    if _pathlike(filename):
        issues.append("workbench model filename column must use a basename")
    measurement = workbench_api.measurement_rows(
        [{"model_id": "probe/nested/model.gguf", "framework": "x", "stage": "image"}]
    )[0]
    if _pathlike(measurement.get("model")):
        issues.append("workbench measurement model column must use a basename")
    ui = workbench_api.ui_metadata()
    stage_rows = ui.get("stages")
    if isinstance(stage_rows, list):
        for row in stage_rows:
            if isinstance(row, dict) and _pathlike(row.get("model")):
                issues.append(f"workbench stage {row.get('id')!r} model label carries a path")
    coding = ui.get("coding")
    if isinstance(coding, dict) and _pathlike(coding.get("framework")):
        issues.append("workbench coding framework label carries a path")
    source = _read(project_cfg.component("workbench").launcher_dir / "ui" / "views" / "models.js")
    if "row.model_id" in source:
        issues.append("models view must render the basename model field, not model_id")
    return issues


def all_issues() -> list[str]:
    return _prose_issues() + _polling_issues() + _model_label_issues()
