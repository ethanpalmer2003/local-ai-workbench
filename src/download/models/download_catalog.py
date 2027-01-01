"""Labeled model sources and exact destinations."""

import argparse
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from src.config import project_config as project_cfg
from src.config.models.catalog import MODELS as MODELS
from src.config.models.types import ModelDownload as ModelDownload
from src.download.models import transfer
from src.download.models.http_transfer import download_verified
from src.download.models.hub_sources import aged_revision, parse_url, require_downloadable
from src.download.models.hub_transfer import download_ranges
from src.download.models.transfer import DOWNLOAD_SECONDS
from src.shared import consent
from src.shared.io.sizes import human_size
from src.shared.io.staleness import content_digest
from src.shared.platform import terminal
from src.shared.tables import render_table


def download_model(
    model: ModelDownload,
    range_download: bool = False,
    resume_file: Path | None = None,
    *,
    data_dir: Path | None = None,
    downloader: Callable[..., Any] | None = None,
    range_loader: Callable[..., Any] | None = None,
    commits_for: Callable[[str, str], list[Any]] | None = None,
) -> None:
    target = model.path if data_dir is None else model.path_in(data_dir)
    if target.is_file() and target.stat().st_size > 0:
        print(f"[SKIP] Already present: {target}")
        return
    if model.url is None:
        raise ValueError(f"No download source recorded for {model.label}: {model.notes}")
    if not model.url.startswith("https://huggingface.co/"):
        if range_download or resume_file:
            raise ValueError("Range/resume mode is only configured for Hugging Face files")
        download_verified(model.url, target, model.sha256)
        return
    source = parse_url(model.url)
    require_downloadable(source)
    print(f"[INFO] {model.label} -> {target}")
    if range_download:
        loader = download_ranges if range_loader is None else range_loader
        windowed = replace(source, cooldown_days=model.cooldown_days)
        revision = aged_revision(windowed, commits_for=commits_for, token=project_cfg.HF_TOKEN)
        aged = replace(source, revision=revision, cooldown_days=model.cooldown_days)
        loader(aged, target, resume_file)
        return
    transfer.download(
        model, options=transfer.TransferOptions(destination=target, downloader=downloader, commits_for=commits_for)
    )


def _verify(models: list[ModelDownload], *, data_dir: Path | None = None) -> int:
    """Hash every installed entry that records a digest, and report what does not match.

    A transfer is checked when it lands, so this is the one question a new transfer cannot answer:
    whether a file installed before that check still matches the digest the catalog records. Nothing
    is downloaded or moved here. A mismatch is a person's decision, not a rewrite.
    """
    base = project_cfg.DATA_DIR if data_dir is None else data_dir
    rows = []
    for model in models:
        path = base / model.destination
        if not path.is_file():
            rows.append((model.label, "missing", "-", "-"))
            continue
        size = human_size(path.stat().st_size)
        recorded = (model.sha256 or "").lower()
        if not recorded:
            rows.append((model.label, "no digest", size, "-"))
            continue
        print(f"[HASH] {model.label}")
        actual = content_digest(path)
        rows.append((model.label, "ok" if actual == recorded else "mismatch", size, actual[:12]))
    print(render_table(rows, ("entry", "state", "size", "sha256")))
    mismatched = [row for row in rows if row[1] == "mismatch"]
    if mismatched:
        print(f"[FAIL] {len(mismatched)} digest mismatch(es)")
        return 1
    print("[OK] every installed file with a recorded digest matches it")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="List model sources or explicitly download selected catalog entries.")
    parser.add_argument("--list", action="store_true", help="List only (also the default)")
    parser.add_argument("--model", nargs="+", choices=[model.label for model in MODELS])
    groups = {part for model in MODELS for part in (model.group, model.group.split("/")[0])}
    parser.add_argument("--group", choices=sorted(groups))
    parser.add_argument("--download", action="store_true", help="Download selected entries. Otherwise only list.")
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Hash every installed entry with a digest and report a mismatch. Nothing moves.",
    )
    parser.add_argument(
        "--range-download",
        action="store_true",
        help="Use authenticated, verified HTTP ranges instead of Hub cache transfer",
    )
    parser.add_argument(
        "--resume-file", type=Path, help="Existing contiguous partial file. Requires --range-download and one model."
    )
    consent.flag(parser)
    return parser


def _matches(model: ModelDownload, args: argparse.Namespace) -> bool:
    return (not args.model or model.label in args.model) and (
        not args.group or model.group == args.group or model.group.startswith(args.group + "/")
    )


def _installed_text(path: Path) -> str:
    """An installed file's size in the one configured unit ladder."""
    return f"yes, {human_size(path.stat().st_size)}"


def _print_models(models: list[ModelDownload]) -> None:
    """One table per listing: the label, whether its file is installed, and its group."""
    rows = [
        (model.label, _installed_text(model.path) if model.path.is_file() else "no", model.group) for model in models
    ]
    print(render_table(rows, ("model", "installed", "group")))
    print(f"[INFO] {len(rows)} model(s); a single entry's URL, target and note: `model_admin where LABEL`")


def _start_downloads(
    models: list[ModelDownload], args: argparse.Namespace, download_fn: Callable[..., Any] | None = None
) -> None:
    fetch_model = download_model if download_fn is None else download_fn
    for model in models:
        if args.range_download:
            fetch_model(model, True, args.resume_file)
        else:
            fetch_model(model)


def main(argv: list[str] | None = None, *, download_fn: Callable[..., Any] | None = None) -> None:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.list and args.download:
        parser.error("--list and --download cannot be combined")
    if args.verify and args.download:
        parser.error("--verify and --download cannot be combined")
    models = [model for model in MODELS if _matches(model, args)]
    if not models:
        parser.error("No catalog entries match the selection")
    if args.verify:
        raise SystemExit(_verify(models))
    if not args.download:
        _print_models(models)
        return
    if args.resume_file and (not args.range_download or len(models) != 1):
        parser.error("--resume-file requires --range-download and exactly one model")
    if args.model:
        missing = [model.label for model in models if model.url is None]
        if missing:
            parser.error(f"Missing source URLs: {', '.join(missing)}")
    models = [model for model in models if model.url is not None]
    if not consent.ask("Model download", DOWNLOAD_SECONDS, args.yes):
        raise SystemExit(1)
    _start_downloads(models, args, download_fn=download_fn)


if __name__ == "__main__":
    code = terminal.reexec_in_visible_console(
        "src.download.models.download_catalog", sys.argv[1:], "Model download", default=True
    )
    if code is not None:
        raise SystemExit(code)
    main()
