#!/usr/bin/env python3
"""Download a Hugging Face snapshot, file, or URL target."""

import argparse
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import huggingface_hub

from src.config import project_config as project_cfg
from src.download.models import download_catalog as download
from src.download.models.hub_sources import QWEN4_REPO_ID, parse_url, require_downloadable
from src.download.models.hub_sources import HubFile as HubFile
from src.download.models.transfer import DOWNLOAD_SECONDS
from src.shared import consent
from src.shared.platform import terminal


def _download_snapshot(
    repo_id: str,
    token: str | None = None,
    revision: str = "main",
    local_dir: Path | None = None,
    *,
    snapshot_download: Callable[..., Any] | None = None,
) -> None:
    """Download a full model snapshot to the HF cache directory.

    - Uses snapshot_download into HF_MODELS_DIR
    """

    if repo_id.lower() == QWEN4_REPO_ID:
        raise ValueError("Qwen4 snapshot download is blocked; download one main shard plus the shared Q8 PLE")
    target = local_dir if local_dir is not None else project_cfg.HF_MODELS_DIR
    target.mkdir(parents=True, exist_ok=True)

    print(f"[INFO] Repo     : {repo_id}")
    print(f"[INFO] Revision : {revision}")
    print(f"[INFO] Target   : {target}")
    print()

    snapshot = huggingface_hub.snapshot_download if snapshot_download is None else snapshot_download
    snapshot(repo_id=repo_id, local_dir=str(target), revision=revision, token=token)

    print("\n[INFO] Download complete!")


def _download_file(
    repo_id: str,
    filename: str,
    token: str | None = None,
    revision: str = "main",
    local_dir: Path | None = None,
    *,
    hub_download: Callable[..., Any] | None = None,
) -> None:
    """Download a single file from a HuggingFace repo.

    - Uses hf_hub_download into HF_MODELS_DIR
    """

    require_downloadable(HubFile(repo_id, filename, revision))
    target = local_dir if local_dir is not None else project_cfg.HF_MODELS_DIR
    target.mkdir(parents=True, exist_ok=True)

    print(f"[INFO] Repo     : {repo_id}")
    print(f"[INFO] File     : {filename}")
    print(f"[INFO] Target   : {target}")
    print()

    fetch = huggingface_hub.hf_hub_download if hub_download is None else hub_download
    path = fetch(
        repo_id=repo_id, filename=filename, repo_type="model", local_dir=str(target), token=token, revision=revision
    )

    print(f"[INFO] Downloaded to: {path}")
    print("[INFO] Done!")


def main(argv: list[str] | None = None, *, file_download: Callable[..., None] | None = None):
    """Default: download full snapshot."""
    given, arguments = consent.take(sys.argv[1:] if argv is None else argv)
    if any(arg in arguments for arg in ("--list", "--model", "--group", "--download")):
        download.main(consent.forward(given, arguments))
        return
    parser = argparse.ArgumentParser(description="Download models/files from HuggingFace.")
    parser.add_argument("--repo", help="HuggingFace repo ID (e.g., Qwen/Qwen3-AUDIOCPP-12Hz-1.7B-CustomVoice)")
    parser.add_argument("--file", help="Single file to download (requires --repo)")
    parser.add_argument("--url", help="Full HuggingFace URL (auto-extracts repo and filename)")
    parser.add_argument("--revision", help="Revision/branch (default: URL revision or main)")
    parser.add_argument("--local-dir", type=Path, help="Destination folder (default: huggingface/models)")
    consent.flag(parser)

    args = parser.parse_args(arguments)

    if not args.repo and not args.url:
        parser.print_help()
        sys.exit(1)
    if not consent.ask("Model download", DOWNLOAD_SECONDS, given):
        raise SystemExit(1)

    repo_id = args.repo
    filename = args.file
    downloader = _download_file if file_download is None else file_download

    if args.url:
        target = parse_url(args.url)
        downloader(
            target.repo_id,
            target.filename,
            token=project_cfg.HF_TOKEN,
            revision=args.revision or target.revision,
            local_dir=args.local_dir,
        )
        return

    if args.file:
        if not repo_id:
            parser.print_help()
            sys.exit(1)
        downloader(
            repo_id, filename, token=project_cfg.HF_TOKEN, revision=args.revision or "main", local_dir=args.local_dir
        )
        return

    if not repo_id:
        parser.print_help()
        sys.exit(1)

    _download_snapshot(repo_id, token=project_cfg.HF_TOKEN, revision=args.revision or "main", local_dir=args.local_dir)


if __name__ == "__main__":
    code = terminal.reexec_in_visible_console(
        "src.download.models.cli_download", sys.argv[1:], "Model download", default=True
    )
    if code is not None:
        raise SystemExit(code)
    main()
