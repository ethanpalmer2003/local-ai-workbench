"""Hugging Face file source URLs shared by both download interfaces."""

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

QWEN4_REPO_ID = "unsloth/qwen4-35b-a3b-gguf"
QWEN4_SHARED_PLE = "UD-Q8_K_XL/Qwen4-35B-A3B-UD-Q8_K_XL-00002-of-00002.gguf"


@dataclass(frozen=True)
class HubFile:
    repo_id: str
    filename: str
    revision: str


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
            "Qwen4 quant PLE shards are blocked. Reuse the shared Q8 PLE entry llamacpp/Qwen4-35B-A3B-Q8_K_XL-PLE"
        )
