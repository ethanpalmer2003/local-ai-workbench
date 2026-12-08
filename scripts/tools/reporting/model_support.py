"""Report which engines this checkout is configured to load for a model name.

It answers the local question only: a catalog entry, a llama.cpp profile, a Strata config or a Loom card that
names the model. Whether an engine upstream supports a new architecture is a different question and needs a
run, so an empty answer here means "nothing is configured", not "impossible".
"""

import argparse
import json
import re
import subprocess
import urllib.error
import urllib.request
from collections.abc import Iterable, Iterator
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.models import catalog
from scripts.config.models.types import ModelDownload
from scripts.launchers import launcher_config as launcher_cfg
from scripts.launchers.llamacpp.llamacpp_profiles import ALL_LLAMACPP_PROFILES
from scripts.shared.tables import render_table

ARCH_SOURCE = "https://raw.githubusercontent.com/ggml-org/llama.cpp/{commit}/src/llama-arch.cpp"
GGUF_VALUE_SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}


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
    """llama.cpp profiles whose model file names the model. A bare name resolves through its catalog."""
    installed = installed or {model.path.name: model.path for model in catalog.load_catalog()}
    for name, profile in sorted(ALL_LLAMACPP_PROFILES.items()):
        if mentions(term, profile.model):
            candidate = Path(profile.model)
            path = candidate if candidate.is_absolute() else installed.get(profile.model)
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


class _GgufHeader:
    """A byte reader for a GGUF header, enough to reach `general.architecture`."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.offset = 0

    def read(self, number: int) -> int:
        value = int.from_bytes(self.data[self.offset : self.offset + number], "little")
        self.offset += number
        return value

    def text(self) -> str:
        size = self.read(8)
        value = self.data[self.offset : self.offset + size].decode("utf-8", "replace")
        self.offset += size
        return value

    def skip(self, kind: int) -> None:
        if kind == 8:
            self.offset += self.read(8)
        elif kind == 9:
            count, element = self.read(4), self.read(4)
            for _ in range(count):
                self.skip(element)
        else:
            self.offset += GGUF_VALUE_SIZES.get(kind, 0)


def gguf_architecture(path: Path) -> str:
    """The `general.architecture` a GGUF declares, read from its header only."""
    with path.open("rb") as handle:
        data = handle.read(1 << 20)
    if data[:4] != b"GGUF":
        raise ValueError(f"not a GGUF file: {path.name}")
    header = _GgufHeader(data)
    header.read(4)  # magic, already checked
    header.read(4)  # version
    header.read(8)  # tensor count
    count = header.read(8)
    for _ in range(count):
        key = header.text()
        kind = header.read(4)
        if kind == 8:
            value = header.text()
            if key == "general.architecture":
                return value
        else:
            header.skip(kind)
    raise ValueError(f"general.architecture is missing from {path.name}")


def supported_architectures(source: str) -> list[str]:
    """The architecture names a llama.cpp source revision maps in `LLM_ARCH_NAMES`."""
    block = source[source.find("LLM_ARCH_NAMES") :][:12000]
    return re.findall(r'LLM_ARCH_[A-Z0-9_]+\s*,\s*"([a-z0-9._-]+)"', block)


def llama_build_commit(bin_dir: Path) -> str:
    result = subprocess.run(
        [str(bin_dir / "llama-server.exe"), "--version"], capture_output=True, text=True, timeout=30, check=False
    )
    match = re.search(r"commit ([0-9a-f]{7,40})", (result.stdout or "") + (result.stderr or ""))
    if not match:
        raise ValueError(f"no build commit in {bin_dir / 'llama-server.exe'} --version")
    return match.group(1)


def fetch_architectures(commit: str, timeout: float = 20.0) -> list[str]:
    url = ARCH_SOURCE.format(commit=commit)
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return supported_architectures(response.read().decode("utf-8", "replace"))


def architecture_report(path: Path, commit: str | None = None) -> tuple[str, str, bool]:
    """The GGUF architecture, the build commit checked, and whether that build lists it."""
    architecture = gguf_architecture(path)
    commit = commit or llama_build_commit(launcher_cfg.LLAMACPP_BUILDS[launcher_cfg.llamacpp_build("coding")].bin_dir)
    return architecture, commit, architecture in fetch_architectures(commit)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("name", nargs="?", help="model name or fragment, for example qwen4 or inkling")
    parser.add_argument("--gguf", type=Path, help="read a GGUF header and check it against the installed build")
    parser.add_argument("--commit", help="llama.cpp commit to read instead of the installed build's")
    parser.add_argument("--list", action="store_true", help="print every architecture the build lists")
    args = parser.parse_args(argv)
    if args.list or args.gguf:
        try:
            if args.list:
                commit = args.commit or llama_build_commit(
                    launcher_cfg.LLAMACPP_BUILDS[launcher_cfg.llamacpp_build("coding")].bin_dir
                )
                print("\n".join(fetch_architectures(commit)))
                return 0
            architecture, commit, known = architecture_report(args.gguf, args.commit)
        except (OSError, ValueError, urllib.error.URLError) as error:
            print(f"[FAIL] {error}")
            return 1
        print(
            f"{args.gguf.name}: architecture {architecture!r}, build {commit}: {'supported' if known else 'not listed'}"
        )
        return 0 if known else 1
    if not args.name:
        parser.error("give a model name, --gguf PATH, or --list")
    found = rows(args.name)
    if not found:
        print(f"No local engine configuration names {args.name!r}.")
        print("That is not proof it cannot run: an engine may load it through a path no config names yet.")
        return 0
    print(render_table(found, ("engine", "where", "model", "ready")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
