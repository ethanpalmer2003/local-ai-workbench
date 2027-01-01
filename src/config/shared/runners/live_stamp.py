"""Skip a live suite when the code it covers has not changed since its last pass.

The stamp is a content hash of the launcher, config, test and benchmark sources. Documentation and
evidence changes do not invalidate it. Set `AI_LIVE_FORCE=1` to run anyway.
"""

import json
import os
import time
from collections.abc import Callable

from src.config import project_config as project_cfg
from src.config.models import api as model_cfg
from src.shared.io import atomic, staleness

INPUT_ROOTS = tuple(
    project_cfg.repo_relative(path)
    for path in (
        project_cfg.LAUNCHERS_DIR,
        project_cfg.CONFIG_DIR,
        project_cfg.TEST_CASES_DIR,
        project_cfg.BENCHMARKS_DIR,
    )
) + tuple(project_cfg.repo_relative(path) for path in project_cfg.BATCH_DIRS)
SUFFIXES = frozenset({".py", ".cjs", ".mjs", ".js", ".html", ".json", ".yaml", ".bat"})
SKIP_PARTS = frozenset({"__pycache__", "state", "output", "old", "retired"})
StampMap = dict[str, dict[str, str]]


def _installation_identity() -> bytes:
    """Installed models and frameworks: size and timestamp, never their bytes."""
    lines: list[str] = []
    for model in model_cfg.MODELS:
        try:
            stat = model.path.stat()
        except OSError:
            lines.append(f"{model.path}:missing")
            continue
        lines.append(f"{model.path}:{stat.st_size}:{stat.st_mtime_ns}")
    for component in project_cfg.COMPONENTS.values():
        root = component.framework_dir
        if not root.is_dir():
            continue
        try:
            lines.append(f"{root}:{root.stat().st_mtime_ns}")
        except OSError:
            continue
        for marker in (".last_update_hash", ".git/HEAD"):
            path = root / marker
            if path.is_file():
                lines.append(f"{path}:{path.read_text(encoding='utf-8', errors='ignore').strip()}")
    return "\n".join(lines).encode()


def fingerprint() -> str:
    """Digest of the sources a live suite covers, plus which models and frameworks are installed."""
    return staleness.tree_fingerprint(
        INPUT_ROOTS, project_cfg.BASE_DIR, SUFFIXES, SKIP_PARTS, extra=_installation_identity()
    )


def _stamps() -> dict[str, dict[str, str]]:
    path = project_cfg.SHARED_STATE_DIR / "live-stamps.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {str(key): value for key, value in payload.items() if isinstance(value, dict)}


def _save(stamps: dict[str, dict[str, str]]) -> None:
    path = project_cfg.SHARED_STATE_DIR / "live-stamps.json"
    atomic.write_text(path, json.dumps(stamps, indent=2) + "\n")


def forced() -> bool:
    return os.environ.get("AI_LIVE_FORCE") == "1"


def _unchanged(
    suite: str,
    targets: list[str],
    *,
    stamps: Callable[[], StampMap] | None = None,
    current: Callable[[], str] | None = None,
) -> bool:
    """True when this target set passed under the current sources."""
    if forced():
        return False
    slots = _stamps() if stamps is None else stamps()
    stamp = slots.get(f"{suite}:{','.join(sorted(targets))}")
    return staleness.matched((stamp or {}).get("fingerprint"), fingerprint() if current is None else current())


def _record(
    suite: str,
    targets: list[str],
    *,
    stamps: Callable[[], StampMap] | None = None,
    save: Callable[[StampMap], None] | None = None,
    current: Callable[[], str] | None = None,
) -> None:
    slots = _stamps() if stamps is None else stamps()
    key = f"{suite}:{','.join(sorted(targets))}"
    slots[key] = {
        "fingerprint": fingerprint() if current is None else current(),
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    (_save if save is None else save)(slots)
