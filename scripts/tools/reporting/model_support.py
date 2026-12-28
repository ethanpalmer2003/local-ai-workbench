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
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.config.llamacpp.profiles import ALL_LLAMACPP_PROFILES
from scripts.config.models import api as model_cfg
from scripts.config.models import catalog
from scripts.config.models.gguf_metadata import inspect_metadata
from scripts.config.models.types import ModelDownload
from scripts.config.shared import memory_units
from scripts.shared.tables import render_table

ARCH_SOURCE = "https://raw.githubusercontent.com/ggml-org/llama.cpp/{commit}/src/llama-arch.cpp"
GGUF_VALUE_SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}


def _mentions(term: str, *values: object) -> bool:
    needle = term.lower()
    return any(needle in str(value).lower() for value in values if value)


def _catalog_rows(term: str, models: Iterable[ModelDownload]) -> Iterator[tuple[str, str, str, str]]:
    """Catalog entries that name the model, with whether their weights are installed."""
    for model in models:
        if _mentions(term, model.label, model.filename, model.url):
            installed = "yes" if model.path.is_file() else "no"
            yield "llama.cpp catalog", model.label, model.path.name, installed


def _profile_rows(term: str, resolve: Callable[[str], Path] | None = None) -> Iterator[tuple[str, str, str, str]]:
    """llama.cpp profiles whose catalog model names the model."""
    for name, profile in sorted(ALL_LLAMACPP_PROFILES.items()):
        if _mentions(term, profile.model):
            path = model_cfg.path(profile.model) if resolve is None else resolve(profile.model)
            yield "llama.cpp profile", name, profile.model, "yes" if path.is_file() else "no"


def _strata_rows(term: str, config_paths: Iterable[Path]) -> Iterator[tuple[str, str, str, str]]:
    """Strata configs whose model, pack or tokenizer path names the model."""
    for path in sorted(config_paths):
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(config, dict):
                raise ValueError("Expected a JSON object")
        except (OSError, ValueError):
            continue
        entries = [config]
        models = config.get("models")
        if isinstance(models, dict):
            shared = config.get("shared") if isinstance(config.get("shared"), dict) else {}
            entries = [
                {**shared, **entry} for entry in models.values() if isinstance(entry, dict) and isinstance(shared, dict)
            ]
        for entry in entries:
            fields = [entry.get("model_name"), entry.get("tokenizer"), *(entry.get("args") or [])]
            if not _mentions(term, *fields):
                continue
            referenced = [
                Path(str(value).replace("{AI_ROOT}", str(project_cfg.BASE_DIR)))
                for value in fields
                if isinstance(value, str) and value.startswith(("{AI_ROOT}", "/", "\\", "C:"))
            ]
            ready = "yes" if referenced and all(item.exists() for item in referenced) else "config"
            yield "Strata config", path.stem, str(entry.get("model_name") or ""), ready


def _loom_rows(term: str, model_root: Path) -> Iterator[tuple[str, str, str, str]]:
    """Loom model cards whose model id names the model."""
    for card in sorted(model_root.rglob("model.json")):
        try:
            document = json.loads(card.read_text(encoding="utf-8"))
            if not isinstance(document, dict):
                raise ValueError("Expected a JSON object")
        except (OSError, ValueError):
            continue
        model_id = str((document.get("model") or {}).get("id") or "")
        if _mentions(term, model_id):
            yield "Loom model card", card.parent.name, model_id, "yes"


def _rows(term: str) -> list[tuple[str, str, str, str]]:
    configs = project_cfg.CONFIG_DIR / "strata"
    return [
        *_catalog_rows(term, catalog.load_catalog()),
        *_profile_rows(term),
        *_strata_rows(term, configs.glob("*.json") if configs.is_dir() else ()),
        *_loom_rows(term, project_cfg.component("loom").models_dir),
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


def _gguf_architecture(path: Path) -> str:
    """The `general.architecture` a GGUF declares, read from its header only.

    magic, already checked
    version
    tensor count
    """
    with path.open("rb") as handle:
        data = handle.read(1 << 20)
    if data[:4] != b"GGUF":
        raise ValueError(f"not a GGUF file: {path.name}")
    header = _GgufHeader(data)
    header.read(4)
    header.read(4)
    header.read(8)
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


def _supported_architectures(source: str) -> list[str]:
    """The architecture names a llama.cpp source revision maps in `LLM_ARCH_NAMES`."""
    block = source[source.find("LLM_ARCH_NAMES") :][:12000]
    return re.findall(r'LLM_ARCH_[A-Z0-9_]+\s*,\s*"([a-z0-9._-]+)"', block)


def _llama_build_commit(bin_dir: Path) -> str:
    result = subprocess.run(
        [str(bin_dir / project_cfg.exe_name("llama-server")), "--version"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    match = re.search(r"commit ([0-9a-f]{7,40})", (result.stdout or "") + (result.stderr or ""))
    if not match:
        raise ValueError(f"no build commit in {bin_dir / project_cfg.exe_name('llama-server')} --version")
    return match.group(1)


def _fetch_architectures(commit: str, timeout: float = 20.0) -> list[str]:
    url = ARCH_SOURCE.format(commit=commit)
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return _supported_architectures(response.read().decode("utf-8", "replace"))


def _architecture_report(path: Path, commit: str | None = None) -> tuple[str, str, bool]:
    """The GGUF architecture, the build commit checked, and whether that build lists it."""
    architecture = _gguf_architecture(path)
    commit = commit or _llama_build_commit(base_cfg.LLAMACPP_BUILDS[base_cfg.llamacpp_build("coding")].bin_dir)
    return architecture, commit, architecture in _fetch_architectures(commit)


@dataclass(frozen=True)
class FitRow:
    n_cpu_moe: int
    gpu_bytes: int


@dataclass(frozen=True)
class FitReport:
    blocks: int
    total_bytes: int
    budget_bytes: int
    rows: list[FitRow]


def _fit_report(tensors: Iterable[tuple[str, int]], total_bytes: int, vram_gb: float, headroom_gb: float) -> FitReport:
    """Per-block expert split for `--n-cpu-moe`, from a GGUF tensor index.

    `tensors` pairs each tensor name with its byte offset. The next offset ends the tensor, so alignment
    padding is counted and the total is a slight over-estimate, which is safe for a fit check. A shard
    with no `blk.N` tensor is refused: that is the PLE-only shard, and its weights are already on the CPU.
    """
    items = list(tensors)
    sized = [
        (name, max(0, (items[index + 1][1] if index + 1 < len(items) else total_bytes) - offset))
        for index, (name, offset) in enumerate(items)
    ]
    layers: dict[int, int] = {}
    other = 0
    for name, size in sized:
        match = re.match(r"blk\.(\d+)\.", name)
        if match is None:
            other += size
            continue
        layer = int(match.group(1))
        if "_exps." in name:
            layers[layer] = layers.get(layer, 0) + size
        else:
            other += size
    if not layers:
        raise ValueError("no blk.N tensors: point at the main shard, not the PLE-only shard")
    blocks = max(layers) + 1
    total = other + sum(layers.values())
    budget = max(0, int((vram_gb - headroom_gb) * 1_000_000_000))
    rows = []
    cpu = 0
    for n_cpu_moe in range(blocks + 1):
        rows.append(FitRow(n_cpu_moe, total - cpu))
        cpu += layers.get(n_cpu_moe, 0)
    return FitReport(blocks, total, budget, rows)


def _print_fit(path: Path, report: FitReport, vram_gb: float, headroom_gb: float) -> None:
    """The rows around the first split that fits, so a safety margin is a visible choice."""
    unit = memory_units.memory_unit()
    total = memory_units.format_memory(report.total_bytes, decimals=2)
    budget = memory_units.format_memory(report.budget_bytes, decimals=2)
    total_vram = memory_units.format_memory(vram_gb * 1e9, decimals=2)
    headroom = memory_units.format_memory(headroom_gb * 1e9, decimals=2)
    print(f"[INFO] {path.name}: {report.blocks} blocks, {total} of weights")
    print(f"[INFO] budget: {total_vram} - {headroom} headroom = {budget}")
    first = next((row for row in report.rows if row.gpu_bytes <= report.budget_bytes), None)
    if first is None:
        print("[INFO] No n-cpu-moe value fits; move more experts to the CPU or lower the context.")
        return
    start = max(0, first.n_cpu_moe - 2)
    end = min(len(report.rows), first.n_cpu_moe + 4)
    table = [
        (
            str(row.n_cpu_moe),
            f"{row.gpu_bytes / unit.divider:.2f}",
            "yes" if row.gpu_bytes <= report.budget_bytes else "no",
        )
        for row in report.rows[start:end]
    ]
    print(render_table(table, ("n-cpu-moe", f"GPU {unit.value}", "fits")))
    print(f"[INFO] first fit: {first.n_cpu_moe}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("name", nargs="?", help="model name or fragment, for example qwen4 or gemma")
    parser.add_argument("--gguf", type=Path, help="read a GGUF header and check it against the installed build")
    parser.add_argument("--commit", help="llama.cpp commit to read instead of the installed build's")
    parser.add_argument("--list", action="store_true", help="print every architecture the build lists")
    parser.add_argument("--fit", type=Path, help="read a MoE GGUF tensor index and report the n-cpu-moe split")
    parser.add_argument("--vram-gb", type=float, default=16.0, help="VRAM budget for --fit (default 16)")
    parser.add_argument("--headroom-gb", type=float, default=1.0, help="VRAM held back for KV and compute (default 1)")
    args = parser.parse_args(argv)
    chosen = [name for name, value in (("--fit", args.fit), ("--gguf", args.gguf), ("--list", args.list)) if value]
    if len(chosen) > 1:
        parser.error(f"choose one of {', '.join(chosen)}")
    if args.fit:
        try:
            inspection = inspect_metadata(args.fit, tensor_index=True)
            tensors = [(str(item["name"]), int(item["offset"])) for item in inspection["tensor_index"] or []]
            report = _fit_report(tensors, args.fit.stat().st_size, args.vram_gb, args.headroom_gb)
        except (OSError, ValueError) as error:
            print(f"[FAIL] {error}")
            return 1
        _print_fit(args.fit, report, args.vram_gb, args.headroom_gb)
        return 0
    if args.list or args.gguf:
        try:
            if args.list:
                commit = args.commit or _llama_build_commit(
                    base_cfg.LLAMACPP_BUILDS[base_cfg.llamacpp_build("coding")].bin_dir
                )
                architectures = _fetch_architectures(commit)
                if architectures:
                    print(render_table([[name] for name in architectures], ("architecture",)))
                return 0
            architecture, commit, known = _architecture_report(args.gguf, args.commit)
        except (OSError, ValueError, urllib.error.URLError) as error:
            print(f"[FAIL] {error}")
            return 1
        print(
            f"[INFO] {args.gguf.name}: architecture {architecture!r}, build {commit}: {'supported' if known else 'not listed'}"
        )
        return 0 if known else 1
    if not args.name:
        parser.error("give a model name, --gguf PATH, or --list")
    found = _rows(args.name)
    if not found:
        print(f"[INFO] No local engine configuration names {args.name!r}.")
        print("[INFO] caveat: unlisted paths may still load it")
        return 0
    print(render_table(found, ("engine", "where", "model", "ready")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
