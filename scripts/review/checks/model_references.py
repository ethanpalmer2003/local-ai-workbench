"""Check that selected and native runtime models resolve to the model catalog.

code that consumes a model asks the catalog. A literal
file link here would be a second owner
"""

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.models import api as models
from scripts.config.speech.both.audiocpp import server as audiocpp_server
from scripts.shared.section_output import emit_findings

MODEL_FILE_URL = re.compile(r"https://huggingface\.co/[\w.\-]+/[\w.\-]+/(?:resolve|blob)/")
LINK_EXCLUDED_AREAS = frozenset({"download", "tests"})


def _normalized(path: str | Path) -> str:
    return str(Path(path).resolve()).casefold()


def _selected_models() -> dict[str, str]:
    """Every string model field on every declared speech workflow stack."""
    selected: dict[str, str] = {}
    fields = [name for name in profile_cfg.SpeechWorkflowDefaults.__dataclass_fields__ if name.endswith("_model")]
    for name, value in vars(profile_cfg).items():
        if not isinstance(value, profile_cfg.SpeechWorkflowDefaults):
            continue
        for field in fields:
            model_id = getattr(value, field)
            if isinstance(model_id, str):
                selected[f"{name}.{field}"] = model_id
    return selected


def _catalog_issues(catalog: dict[str, Any]) -> list[str]:
    labels = [model.label for model in models.MODELS]
    duplicates = sorted(label for label, count in Counter(labels).items() if count > 1)
    issues = [f"Duplicate catalog ID: {label}" for label in duplicates]
    issues.extend(
        f"{owner} references unknown catalog ID: {model_id}"
        for owner, model_id in _selected_models().items()
        if model_id not in catalog
    )
    return issues


def _runtime_entry_issues(item: object, catalog: dict[str, Any], paths: dict[str, str]) -> list[str]:
    if not isinstance(item, dict):
        return ["AudioCpp server config contains a non-object model entry"]
    model_id, model_path = item.get("id"), item.get("path")
    if not isinstance(model_id, str) or not isinstance(model_path, str):
        return ["AudioCpp model entry must have string 'id' and 'path' fields"]
    registered = catalog.get(model_id)
    if registered is not None:
        if _normalized(model_path) != _normalized(registered.path):
            return [f"AudioCpp model {model_id} path differs from catalog path {registered.path}"]
        return []
    if _normalized(model_path) not in paths:
        return [f"AudioCpp model {model_id} has no matching catalog model/path"]
    return []


def _runtime_issues(runtime_models: list[Any], catalog: dict[str, Any], paths: dict[str, str]) -> list[str]:
    runtime_ids = [item["id"] for item in runtime_models if isinstance(item, dict) and isinstance(item.get("id"), str)]
    duplicates = sorted(model_id for model_id, count in Counter(runtime_ids).items() if count > 1)
    issues = [f"Duplicate AudioCpp runtime ID: {model_id}" for model_id in duplicates]
    for item in runtime_models:
        issues.extend(_runtime_entry_issues(item, catalog, paths))
    return issues


def _proxy_issues(runtime_models: list[Any]) -> list[str]:
    accepted = set(speech_cfg.AUDIOCPP_PROXY_ACCEPTED_MODELS)
    speech_ids = {
        item["id"]
        for item in runtime_models
        if isinstance(item, dict) and item.get("task") in {"tts", "clon"} and isinstance(item.get("id"), str)
    }
    return [
        *(
            f"AudioCpp proxy accepts an ID absent from server.json: {model_id}"
            for model_id in sorted(accepted - speech_ids)
        ),
        *(
            f"AudioCpp server TTS ID is not accepted by the proxy: {model_id}"
            for model_id in sorted(speech_ids - accepted)
        ),
    ]


def _provenance_issues(models_in_catalog: dict[str, Any]) -> list[str]:
    """An installed weight must be re-fetchable or byte-pinned: a source link, or a hash of the bytes.

    A local overlay entry may have no public link, but leaving both blank means a lost file cannot be
    recognized or fetched again, so that gap fails the check instead of waiting to be noticed.
    """
    return [
        f"Installed model has neither a source link nor a sha256: {label}"
        for label, model in models_in_catalog.items()
        if model.path.is_file() and not model.url and not model.sha256
    ]


def _link_paths(root: Path | None = None) -> list[Path]:
    """Production Python outside download builders and tests, across every area."""
    base = project_cfg.SCRIPTS_DIR if root is None else root
    found: list[Path] = []
    for path in base.rglob("*.py"):
        relative = path.relative_to(base)
        if "__pycache__" in relative.parts or relative.parts[0] in LINK_EXCLUDED_AREAS:
            continue
        found.append(path)
    return sorted(found)


def _link_issues(paths: list[Path] | None = None) -> list[str]:
    """A model file link belongs to the catalog or the local overlay. Consumer code asks the catalog.

    Docs and evidence may quote a link, and the download package builds URLs from parsed ones, so
    every other production Python source is scanned here.
    """
    issues = []
    for path in _link_paths() if paths is None else paths:
        try:
            shown = path.relative_to(project_cfg.BASE_DIR).as_posix()
        except ValueError:
            shown = path.as_posix()
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if MODEL_FILE_URL.search(line):
                issues.append(f"Model file link outside the catalog: {shown}:{number}")
    return issues


def _inspect() -> list[str]:
    catalog = {model.label: model for model in models.MODELS}
    paths = {_normalized(model.path): model.label for model in models.MODELS}
    issues = _catalog_issues(catalog)
    issues.extend(_provenance_issues(catalog))
    issues.extend(_link_issues())
    try:
        runtime = audiocpp_server.read()
    except (OSError, json.JSONDecodeError) as error:
        return [*issues, f"Cannot read AudioCpp server config: {error}"]
    runtime_models = runtime.get("models", [])
    if not isinstance(runtime_models, list):
        return [*issues, "AudioCpp server config 'models' must be a list"]
    issues.extend(_runtime_issues(runtime_models, catalog, paths))
    issues.extend(_proxy_issues(runtime_models))
    return issues


def main() -> int:
    issues = _inspect()
    if issues:
        emit_findings(issues)
        return 1
    print("[OK] selections match model catalog")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
