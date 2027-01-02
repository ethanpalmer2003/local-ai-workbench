"""Install missing catalog models and bring installed ones up to date."""

import argparse
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import huggingface_hub
from tqdm import tqdm

from src.config import project_config as project_cfg
from src.config.models import catalog
from src.config.models.catalog import MODELS
from src.config.models.types import ModelDownload
from src.config.shared.adoption import COOLDOWN_DAYS
from src.download.models import transfer, updates
from src.download.models.hub_sources import parse_url
from src.download.models.transfer import DOWNLOAD_SECONDS
from src.shared import consent
from src.shared.platform import terminal
from src.shared.tables import render_table
from src.tools.maintenance import model_admin


@dataclass
class Action:
    kind: str
    model: ModelDownload
    entry: dict[str, Any] | None = None
    expected: int | None = None

    @property
    def label(self) -> str:
        return str(self.entry["label"]) if self.entry else self.model.label


def _file_for(api: updates.Hub, old: ModelDownload, repo: str) -> str | None:
    """The newer repo's file: the old name with the new version, or a unique same-quant match.

    - an unreachable repo is reported as no candidate
    """
    name = Path(old.filename or old.path.name).name
    version = updates.RELEASE.search(repo.rsplit("/", 1)[-1])
    match = updates.FILE_VERSION.search(name)
    if version is None or match is None:
        return None
    try:
        files = list(api.list_repo_files(repo))
    except Exception:
        return None
    swapped = f"{name[: match.start()]}-v{version.group('version')}{name[match.end() :]}"
    if swapped in files:
        return swapped
    matches = [item for item in files if item.endswith(name[match.end() :]) and "/" not in item]
    return matches[0] if len(matches) == 1 else None


def _entry(old: ModelDownload, filename: str, repo: str) -> dict[str, Any]:
    base = Path(filename).name
    return {
        "category": old.category,
        "label": f"{old.group}/{Path(base).stem}",
        "filename": base,
        "url": f"https://huggingface.co/{repo}/blob/main/{filename}",
        "notes": old.notes,
        "sha256": None,
        "source_page": old.source_page,
    }


def _upgrade(api: updates.Hub, model: ModelDownload) -> Action | None:
    release = (
        updates.latest_release(api, parse_url(model.url).repo_id, getattr(model, "cooldown_days", COOLDOWN_DAYS))
        if model.url
        else None
    )
    if release is None:
        return None
    newer_repo, _ = release
    filename = _file_for(api, model, newer_repo)
    if filename is None:
        tqdm.write(f"[WARN] {model.label}: {newer_repo} has no matching file; skipped")
        return None
    return Action("upgrade", model, _entry(model, filename, newer_repo))


def _plan(api: updates.Hub, models: list[ModelDownload]) -> list[Action]:
    """Upgrades for versioned families with a newer release, and refreshes for size drift."""
    actions: list[Action] = []
    for model in models:
        if not model.url:
            continue
        row = updates.check(model, api)
        if row.newer:
            upgrade = _upgrade(api, model)
            if upgrade is not None:
                actions.append(upgrade)
            continue
        if row.source in {"missing", "unreachable"}:
            tqdm.write(f"[WARN] {model.label}: source is {row.source}; skipped")
            continue
        if not model.path.is_file():
            actions.append(Action("install", model, expected=row.upstream_bytes))
        elif row.source == "changed":
            actions.append(Action("refresh", model, expected=row.upstream_bytes))
    return actions


@dataclass(frozen=True)
class UpgradeSeams:
    references: Callable[[ModelDownload], tuple[list[Any], list[Any]]] | None = None
    entry_home: Callable[[str], Path] | None = None
    upsert: Callable[[dict[str, Any], Path], Any] | None = None
    get: Callable[[str], ModelDownload] | None = None
    download: Callable[[ModelDownload], Any] | None = None
    remove: Callable[[str], Any] | None = None
    replace: Callable[..., int] | None = None


@dataclass(frozen=True)
class RefreshSeams:
    fetch: Callable[..., Path] | None = None
    move: Callable[..., Any] | None = None


@dataclass(frozen=True)
class InstallSeams:
    fetch: Callable[..., Path] | None = None


def _apply_upgrade(action: Action, *, seams: UpgradeSeams | None = None) -> bool:
    """- a failed download must leave the old entry in place."""
    active = UpgradeSeams() if seams is None else seams
    references = model_admin.references if active.references is None else active.references
    entry_home = catalog.entry_home if active.entry_home is None else active.entry_home
    upsert = catalog.upsert_entry if active.upsert is None else active.upsert
    get = catalog.get if active.get is None else active.get
    download = transfer.download if active.download is None else active.download
    remove = catalog.remove_entry if active.remove is None else active.remove
    replace = model_admin.command_replace if active.replace is None else active.replace
    old = action.model
    entry = action.entry
    if entry is None:
        tqdm.write(f"[FAIL] {old.label}: upgrade action has no catalog entry")
        return False
    refs, _ = references(old)
    if any(ref.source.startswith("Strata:") for ref in refs):
        tqdm.write(f"[SKIP] {old.label}: a Strata config references the old path")
        return True
    upsert(entry, entry_home(old.label))
    new = get(action.label)
    try:
        download(new)
    except Exception as error:
        remove(action.label)
        tqdm.write(f"[FAIL] {old.label} -> {action.label}: {error}")
        return False
    return replace(old, new, apply=True, include_docs=False) == 0


def _apply_install(action: Action, *, seams: InstallSeams | None = None) -> bool:
    active = InstallSeams() if seams is None else seams
    fetch = transfer.fetch if active.fetch is None else active.fetch
    model = action.model
    try:
        part = fetch(model, action.expected)
        transfer.commit(part, model.path)
    except Exception as error:
        tqdm.write(f"[FAIL] {model.label}: {error}")
        return False
    tqdm.write(f"[OK] Installed {model.label}")
    return True


def _apply_refresh(action: Action, *, seams: RefreshSeams | None = None) -> bool:
    active = RefreshSeams() if seams is None else seams
    fetch = transfer.fetch if active.fetch is None else active.fetch
    move = model_admin.move_to_trash if active.move is None else active.move
    model = action.model
    if not model.url or not model.url.startswith("https://huggingface.co/"):
        tqdm.write(f"[SKIP] {model.label}: refresh is only implemented for Hub files")
        return True
    try:
        part = fetch(model, action.expected)
        size = part.stat().st_size
        if model.path.is_file():
            move(model.path, str(time.time_ns()))
        transfer.commit(part, model.path)
        tqdm.write(f"[OK] Refreshed {model.label} ({size} bytes)")
        return True
    except Exception as error:
        tqdm.write(f"[FAIL] {model.label}: {error}")
        return False


def _update_arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", help="update only these catalog labels")
    parser.add_argument("--dry-run", action="store_true", help="Show the plan without downloading or replacing")
    consent.flag(parser)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """asked before the first network call: a question that arrives after a plan reads as a hung run."""
    raw_args = sys.argv[1:] if argv is None else argv
    args = _update_arguments([arg for arg in raw_args if arg not in {terminal.FLAG, terminal.NO_FLAG}])
    if not args.dry_run and not consent.ask("Model update", DOWNLOAD_SECONDS, args.yes):
        return 1

    api = huggingface_hub.HfApi(token=project_cfg.HF_TOKEN)
    actions = _plan(api, updates.sourced_models(args.only, MODELS))
    if not actions:
        print("[OK] Nothing to update: no newer releases and no size drift.")
        return 0
    rows = [(action.kind, action.model.label, action.label if action.entry else "") for action in actions]
    print(render_table(rows, ("action", "model", "replaces")))
    if args.dry_run:
        print("\n[NEXT] without --dry-run: download, replace, retire weights")
        return 0
    failed = 0
    with tqdm(total=len(actions), desc="models", ascii=True, unit="action") as bar:
        for action in actions:
            bar.set_postfix_str(action.kind)
            if action.kind == "upgrade":
                ok = _apply_upgrade(action)
            elif action.kind == "install":
                ok = _apply_install(action)
            else:
                ok = _apply_refresh(action)
            bar.update(1)
            if not ok:
                failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    code = terminal.reexec_in_visible_console(
        "src.download.models.update_models", sys.argv[1:], "Model update", default=True
    )
    if code is not None:
        raise SystemExit(code)
    raise SystemExit(main())
