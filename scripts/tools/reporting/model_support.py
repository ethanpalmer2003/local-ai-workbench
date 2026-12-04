"""Report which engines this checkout is configured to load for a model name.

It answers the local question only: a catalog entry, a llama.cpp profile, a Strata config or a Loom card that
names the model. Whether an engine upstream supports a new architecture is a different question and needs a
run, so an empty answer here means "nothing is configured", not "impossible".
"""

import argparse
import json
from collections.abc import Iterable, Iterator
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.models import catalog
from scripts.config.models.types import ModelDownload
from scripts.launchers.llamacpp.llamacpp_profiles import ALL_LLAMACPP_PROFILES
from scripts.shared.tables import render_table


def mentions(term: str, *values: object) -> bool:
    needle = term.lower()
    return any(needle in str(value).lower() for value in values if value)


def catalog_rows(term: str, models: Iterable[ModelDownload]) -> Iterator[tuple[str, str, str, str]]:
    """Catalog entries that name the model, with whether their weights are installed."""
    for model in models:
        if mentions(term, model.label, model.filename, model.url):
            installed = "yes" if model.path.is_file() else "no"
            yield "llama.cpp catalog", model.label, model.path.name, installed


def profile_rows(term: str, installed: dict[str, Path] | None = None) -> Iterator[tuple[str, str, str, str]]:
    """llama.cpp profiles whose model file names the model; the file is a name, so the catalog resolves it."""
    installed = installed or {model.path.name: model.path for model in catalog.load_catalog()}
    for name, profile in sorted(ALL_LLAMACPP_PROFILES.items()):
        if mentions(term, profile.model):
            path = installed.get(profile.model)
            yield "llama.cpp profile", name, profile.model, "yes" if path and path.is_file() else "no"


def strata_rows(term: str, config_paths: Iterable[Path]) -> Iterator[tuple[str, str, str, str]]:
    """Strata configs whose model, pack or tokenizer path names the model."""
    for path in sorted(config_paths):
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        fields = [config.get("model_name"), config.get("tokenizer"), *(config.get("args") or [])]
        if not mentions(term, *fields):
            continue
        referenced = [
            Path(str(value).replace("{AI_ROOT}", str(project_cfg.BASE_DIR)))
            for value in fields
            if isinstance(value, str) and value.startswith(("{AI_ROOT}", "/", "\\", "C:"))
        ]
        ready = "yes" if referenced and all(item.exists() for item in referenced) else "config"
        yield "Strata config", path.stem, str(config.get("model_name") or ""), ready


def loom_rows(term: str, model_root: Path) -> Iterator[tuple[str, str, str, str]]:
    """Loom model cards whose model id names the model."""
    for card in sorted(model_root.rglob("model.json")):
        try:
            document = json.loads(card.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        model_id = str((document.get("model") or {}).get("id") or "")
        if mentions(term, model_id):
            yield "Loom model card", card.parent.name, model_id, "yes"


def rows(term: str) -> list[tuple[str, str, str, str]]:
    configs = project_cfg.CONFIG_DIR / "strata"
    return [
        *catalog_rows(term, catalog.load_catalog()),
        *profile_rows(term),
        *strata_rows(term, configs.glob("*.json") if configs.is_dir() else ()),
        *loom_rows(term, project_cfg.component("loom").models_dir),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("name", help="model name or fragment, for example qwen4 or inkling")
    args = parser.parse_args(argv)
    found = rows(args.name)
    if not found:
        print(f"No local engine configuration names {args.name!r}.")
        print("That is not proof it cannot run: an engine may load it through a path no config names yet.")
        return 0
    print(render_table(found, ("engine", "where", "model", "ready")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
