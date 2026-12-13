"""Labeled model sources and exact destinations. Inactive candidates remain discoverable."""

import argparse
from pathlib import Path

from scripts.config.models.catalog import MODELS as MODELS
from scripts.config.models.types import ModelDownload as ModelDownload
from scripts.download.models import transfer
from scripts.download.models.http_transfer import download_verified
from scripts.download.models.hub_sources import parse_url
from scripts.download.models.hub_transfer import download_ranges
from scripts.download.models.transfer import DOWNLOAD_SECONDS
from scripts.shared import consent
from scripts.shared.tables import render_table


def download_model(model: ModelDownload, range_download: bool = False, resume_file: Path | None = None) -> None:
    if model.path.is_file() and model.path.stat().st_size > 0:
        print(f"[SKIP] Already present: {model.path}")
        return
    if model.url is None:
        raise ValueError(f"No download source recorded for {model.label}: {model.notes}")
    if not model.url.startswith("https://huggingface.co/"):
        if range_download or resume_file:
            raise ValueError("Range/resume mode is only configured for Hugging Face files")
        download_verified(model.url, model.path, model.sha256)
        return
    print(f"[INFO] {model.label} -> {model.path}")
    if range_download:
        download_ranges(parse_url(model.url), model.path, resume_file)
        return
    transfer.download(model)


def _verify(models: list[ModelDownload]) -> int:
    """Hash every installed entry that records a digest, and report what does not match.

    A transfer is checked when it lands, so this is the one question a new transfer cannot answer:
    whether a file installed before that check still matches the digest the catalog records. Nothing
    is downloaded or moved here. A mismatch is a person's decision, not a rewrite.
    """
    rows = []
    for model in models:
        if not model.path.is_file():
            rows.append((model.label, "missing", "-", "-"))
            continue
        size = f"{model.path.stat().st_size / 2**20:.0f} MiB"
        recorded = (model.sha256 or "").lower()
        if not recorded:
            rows.append((model.label, "no digest", size, "-"))
            continue
        print(f"[HASH] {model.label}")
        actual = transfer.file_digest(model.path)
        rows.append((model.label, "ok" if actual == recorded else "mismatch", size, actual[:12]))
    print(render_table(rows, ("entry", "state", "size", "sha256")))
    mismatched = [row for row in rows if row[1] == "mismatch"]
    if mismatched:
        print(f"[FAIL] {len(mismatched)} installed file(s) do not match the catalog digest")
        return 1
    print("[OK] every installed file with a recorded digest matches it")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="List model sources or explicitly download selected catalog entries.")
    parser.add_argument("--list", action="store_true", help="List only (also the default)")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--model", nargs="+", choices=[model.label for model in MODELS])
    selection.add_argument("--active", action="store_true", help="Select entries marked in_use")
    selection.add_argument("--inactive", action="store_true", help="List old, optional, or unresolved entries")
    groups = {part for model in MODELS for part in (model.group, model.group.split("/")[0])}
    parser.add_argument("--group", choices=sorted(groups))
    parser.add_argument("--download", action="store_true", help="Download selected entries; otherwise only list")
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Hash every installed entry that records a digest and report a mismatch; nothing moves",
    )
    parser.add_argument(
        "--range-download",
        action="store_true",
        help="Use authenticated, verified HTTP ranges instead of Hub cache transfer",
    )
    parser.add_argument(
        "--resume-file", type=Path, help="Existing contiguous partial file; requires --range-download and one model"
    )
    consent.flag(parser)
    return parser


def _matches(model: ModelDownload, args: argparse.Namespace) -> bool:
    return (
        (not args.model or model.label in args.model)
        and (not args.active or model.in_use)
        and (not args.inactive or not model.in_use)
        and (not args.group or model.group == args.group or model.group.startswith(args.group + "/"))
    )


def _installed_text(path: Path) -> str:
    """An installed file's size in the unit that keeps it readable. A voice tensor is not 0 MiB."""
    size = path.stat().st_size
    return f"yes, {size / 2**20:.0f} MiB" if size >= 2**20 else f"yes, {size / 1024:.0f} KiB"


def _print_models(models: list[ModelDownload]) -> None:
    """One table per listing: the state, the label, whether its file is installed, and its group."""
    rows = [
        (
            "in use" if model.in_use else "inactive",
            model.label,
            _installed_text(model.path) if model.path.is_file() else "no",
            model.group,
        )
        for model in models
    ]
    print(render_table(rows, ("state", "model", "installed", "group")))
    print(f"[INFO] {len(rows)} model(s); a single entry's URL, target and note: `model_admin where LABEL`")


def _start_downloads(models: list[ModelDownload], args: argparse.Namespace) -> None:
    for model in models:
        if args.range_download:
            download_model(model, True, args.resume_file)
        else:
            download_model(model)


def main(argv: list[str] | None = None) -> None:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.list and args.download:
        parser.error("--list and --download cannot be combined")
    if args.verify and args.download:
        parser.error("--verify and --download cannot be combined")
    if args.download and not (args.model or args.active):
        parser.error("Downloads require --model or --active; use --list to inspect first")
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
    missing = [model.label for model in models if model.url is None]
    if missing:
        parser.error(f"Missing source URLs: {', '.join(missing)}")
    if not consent.ask("Model download", DOWNLOAD_SECONDS, args.yes):
        raise SystemExit(1)
    _start_downloads(models, args)


if __name__ == "__main__":
    main()
