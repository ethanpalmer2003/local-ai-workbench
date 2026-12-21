"""Read AudioCpp's editable native JSON base. Launch overrides stay in the launcher."""

from pathlib import Path
from typing import Any

from scripts.config import paths
from scripts.config import project_config as project_cfg

CONFIG_PATH = project_cfg.CONFIG_DIR / "speech/both/audiocpp/server.json"


def read(path: Path | None = None) -> dict[str, Any]:
    return paths.load_json(CONFIG_PATH if path is None else path)


def model_entry(model_id: str, path: Path | None = None) -> dict[str, Any] | None:
    models = read(path).get("models", [])
    if not isinstance(models, list):
        raise ValueError("AudioCpp server config 'models' must be a list")
    return next((item for item in models if isinstance(item, dict) and item.get("id") == model_id), None)


def request_defaults(model_id: str, path: Path | None = None) -> dict[str, Any]:
    entry = model_entry(model_id, path)
    options = entry.get("default_request_options") if entry else None
    return dict(options) if isinstance(options, dict) else {}


def required_text_default(model_id: str, key: str, path: Path | None = None) -> str:
    value = request_defaults(model_id, path).get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"AudioCpp server config has no string {key} default for {model_id}")
    return value
