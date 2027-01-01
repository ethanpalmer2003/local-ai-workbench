"""Hugging Face file source URLs shared by both download interfaces."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import unquote, urlsplit

import huggingface_hub

QWEN4_REPO_ID = "unsloth/qwen4-35b-a3b-gguf"
QWEN4_SHARED_PLE = "UD-Q8_K_XL/Qwen4-35B-A3B-UD-Q8_K_XL-00002-of-00002.gguf"


@dataclass(frozen=True)
class HubFile:
    repo_id: str
    filename: str
    revision: str
    cooldown_days: int = 3


class RevisionTooYoungError(Exception):
    """No aged commit exists to download at. the download defers instead of taking fresh code."""


def aged_revision(
    source: HubFile, *, commits_for: Callable[[str, str], list[Any]] | None = None, token: str | bool | None = None
) -> str:
    """The revision to download at: the pin itself when aged, else the newest commit outside the window.

    A pinned commit inside the window defers rather than substituting an ancestor, because catalog digests are
    recorded against the pin. An unparsable commit stamp counts as aged: no evidence of youth, no deferral.
    """
    if commits_for is None:

        def commits_for(repo_id: str, revision: str) -> list[Any]:
            return huggingface_hub.HfApi(token=token).list_repo_commits(repo_id, revision=revision)

    pinned = bool(re.fullmatch(r"[0-9a-fA-F]{40}", source.revision))
    now = datetime.now(UTC)
    for commit in commits_for(source.repo_id, source.revision):
        created = commit.created_at
        if created is not None and created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        age_days = None if created is None else (now - created).total_seconds() / 86400
        if pinned:
            if str(commit.commit_id).lower() == source.revision.lower():
                if age_days is not None and age_days < source.cooldown_days:
                    break
                return str(commit.commit_id)
            continue
        if age_days is None or age_days >= source.cooldown_days:
            return str(commit.commit_id)
    raise RevisionTooYoungError(
        f"{source.repo_id}@{source.revision}: no commit at least {source.cooldown_days}d old; deferred"
    )


def parse_url(url: str) -> HubFile:
    """Read a Hub file URL, preserving its revision and excluding query parameters."""
    parsed = urlsplit(url)
    match = re.fullmatch(r"/([^/]+/[^/]+)/(?:blob|resolve|tree)/([^/]+)/(.+)", parsed.path)
    if parsed.hostname != "huggingface.co" or not match:
        raise ValueError(f"Invalid HuggingFace URL:\n{url}")
    return HubFile(unquote(match.group(1)), unquote(match.group(3)), unquote(match.group(2)))


def _bundled_qwen4_table(source: HubFile) -> bool:
    """Whether a Hub source is a per-quant Qwen4 PLE table instead of a main model shard."""
    if source.repo_id.lower() != QWEN4_REPO_ID:
        return False
    name = source.filename.lower()
    if name == QWEN4_SHARED_PLE.lower():
        return False
    return name.endswith("-00002-of-00002.gguf") or name.startswith("engram/") or name.endswith(".gguf_file")


def require_downloadable(source: HubFile) -> None:
    """Refuse a bundled Qwen4 PLE table. Every Qwen4 quant reuses the one shared Q8 PLE."""
    if _bundled_qwen4_table(source):
        raise ValueError(
            "Qwen4 quant PLE shards are blocked. Reuse the shared Q8 PLE entry "
            "llm/coding_models/Qwen4-35B-A3B-Q8_K_XL-PLE.gguf"
        )
