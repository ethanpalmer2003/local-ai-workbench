"""Commit-message privacy: the local overlay and env secrets never enter tracked history.

A commit message is tracked forever. This hook runs at commit-msg time, before the commit exists,
and refuses a message naming anything only the local overlay or env file knows. That covers overlay
model labels and filenames, their name and media tokens and source pages, env secret values, and
absolute home paths. Findings name the offending overlay term, and only the key name for env
secrets.
"""

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlparse

import yaml

from scripts.config import local_overlay
from scripts.config import project_config as project_cfg
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import emit_findings

HOME_PATH = re.compile(r"[A-Za-z]:\\Users\\[^\s\\]+")
MIN_SECRET = 6


GENERIC_TOKENS = {
    "gguf",
    "safetensors",
    "bin",
    "model",
    "models",
    "https",
    "http",
    "www",
    "com",
    "org",
    "net",
    "io",
    "co",
    "blob",
    "tree",
    "main",
    "resolve",
    "private",
    "style",
}


def _media_tokens(text: str, min_len: int = 3) -> set[str]:
    """Name and media words inside a label, filename or source page, minus generic format words."""
    return {
        token
        for token in re.split(r"[^A-Za-z0-9]+", text.lower())
        if len(token) >= min_len and not token.isdigit() and token not in GENERIC_TOKENS
    }


def _source_tokens(url: str) -> set[str]:
    """Tokens from a source page's final path segment only: scheme and host name generic places, not names."""
    segment = urlparse(url).path.rsplit("/", 1)[-1]
    return _media_tokens(segment, min_len=4)


def _public_tokens() -> set[str]:
    """Vocabulary the tracked catalog already publishes: overlay-only means absent from it."""
    path = project_cfg.MODELS_CONFIG_DIR / "catalog.json"
    if not path.is_file():
        return set()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Expected a JSON object")
    except (OSError, json.JSONDecodeError):
        return set()
    tokens: set[str] = set()
    for model in payload.get("models", []):
        if isinstance(model, dict):
            for key in ("label", "filename", "url"):
                tokens.update(_media_tokens(str(model.get(key, ""))))
    return tokens


def _overlay_terms(overlay_path: Path) -> list[str]:
    """Overlay labels, filenames, and the name tokens inside them and their source pages."""
    payload = {}
    if overlay_path.is_file():
        try:
            payload = yaml.safe_load(overlay_path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            payload = {}
    models = payload.get("models", []) if isinstance(payload, dict) else []
    public = _public_tokens()
    terms = []
    for model in models:
        if not isinstance(model, dict):
            continue
        for key in ("label", "filename"):
            value = str(model.get(key, ""))
            if value:
                terms.extend([value, Path(value).name])
                stem = value.split("/", 1)[-1] if key == "label" else Path(value).stem
                terms.extend(_media_tokens(stem) - public)
        terms.extend(_source_tokens(str(model.get("source_page", ""))) - public)
    return sorted(set(terms))


def _env_secrets(env_path: Path) -> list[tuple[str, str]]:
    """Env (key, value) pairs worth keeping out of tracked history."""
    secrets = []
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, _, value = line.partition("=")
                cleaned = value.strip().strip("\"'")
                if len(cleaned) >= MIN_SECRET:
                    secrets.append((key.strip(), cleaned))
    return secrets


def _private_terms(overlay_path: Path, env_path: Path) -> tuple[list[str], list[tuple[str, str]]]:
    """(overlay terms, (env key, value) pairs) whose values must never appear in a commit message."""
    return _overlay_terms(overlay_path), _env_secrets(env_path)


def _match_offset(term: str, message: str, lowered: str) -> int | None:
    """Where `term` first matches in `message`, or None. Single tokens match whole words."""
    if re.fullmatch(r"[A-Za-z0-9]+", term):
        match = re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", message, re.IGNORECASE)
        return match.start() if match else None
    index = lowered.find(term.lower())
    return index if index >= 0 else None


def _line_at(message: str, offset: int) -> int:
    """The 1-based line holding `offset` in `message`."""
    return message.count("\n", 0, offset) + 1


def _find_leaks(message: str, terms: list[str], secrets: list[tuple[str, str]], message_path: Path) -> list[str]:
    """Privacy findings for one commit message text, located in `message_path`.

    a label match already covers its basename and
    tokens: report the longest matches only
    """
    where = display_path(message_path)
    found = []
    lowered = message.lower()
    offsets = {}
    for term in terms:
        offset = _match_offset(term, message, lowered)
        if offset is not None:
            offsets[term] = offset
    for term, offset in offsets.items():
        if not any(term.lower() in other.lower() and term != other for other in offsets):
            found.append(f"{where}:{_line_at(message, offset)}: overlay term {term!r} in message")
    for key, value in secrets:
        if (index := message.find(value)) >= 0:
            found.append(f"{where}:{_line_at(message, index)}: secret value for {key} in message")
    if match := HOME_PATH.search(message):
        found.append(f"{where}:{_line_at(message, match.start())}: absolute home path in message")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("message_file", nargs="?", help="commit message file (default: .git/COMMIT_EDITMSG)")
    args = parser.parse_args(argv)
    path = Path(args.message_file) if args.message_file else project_cfg.COMMIT_EDITMSG_PATH
    message = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    terms, secrets = _private_terms(local_overlay.model_overlay_path(), project_cfg.DATA_DIR / ".env")
    findings = _find_leaks(message, terms, secrets, path)
    emit_findings(findings)
    print("[OK] Privacy: commit message clean" if not findings else "[FAIL] Privacy: commit message refused")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
