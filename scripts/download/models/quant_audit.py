"""Audit installed catalog models for quantization level and flag high-quant weights.

Reads the GGUF header metadata or safetensors dtype for each installed catalog entry, prints a
table sorted with high-quant models first, and suggests moving high quants down to Q4 where a
smaller compatible quant exists. A missing quant is left unknown rather than guessed.

Run: `python -m scripts.download.models.quant_audit --high-only`.
"""

import argparse
import json
import re
import struct
from collections import Counter
from pathlib import Path

from scripts.config.models import api as model_cfg
from scripts.config.models import catalog
from scripts.config.models.gguf_metadata import read_metadata
from scripts.shared.tables import render_table

QUANT_TOKEN = re.compile(
    r"(?i)(?<![A-Za-z0-9])"
    r"(IQ\d(?:_[A-Z0-9]+)*|Q\d(?:_[A-Z0-9]+)*|BF16|FP16|F16|FP32|F32|FP8[A-Z0-9_]*|"
    r"INT8[A-Z0-9_]*|MXFP8|NVFP4|W4A8[A-Z0-9_]*)"
    r"(?![A-Za-z0-9])"
)
FILE_TYPE_QUANTS = {
    0: "F32",
    1: "F16",
    2: "Q4_0",
    3: "Q4_1",
    4: "Q4_1_SOME_F16",
    7: "Q8_0",
    8: "Q5_0",
    9: "Q5_1",
    10: "Q2_K",
    11: "Q3_K_S",
    12: "Q3_K_M",
    13: "Q3_K_L",
    14: "Q4_K_S",
    15: "Q4_K_M",
    16: "Q5_K_S",
    17: "Q5_K_M",
    18: "Q6_K",
    19: "IQ2_XXS",
    20: "IQ2_XS",
    21: "Q2_K_S",
    22: "IQ3_XS",
    23: "IQ3_XXS",
    24: "IQ1_S",
    25: "IQ4_NL",
    26: "IQ3_S",
    27: "IQ3_M",
    28: "IQ2_S",
    29: "IQ2_M",
    30: "IQ4_XS",
    31: "IQ1_M",
    32: "BF16",
}
SAFETENSORS_DTYPES = {"BF16": "BF16", "F16": "FP16", "F32": "FP32", "F8_E4M3": "FP8"}
AUXILIARY_WORDS = ("lora", "vae", "mmproj", "upscaler", "tokenizer", "silero-vad")


def _is_auxiliary(model: model_cfg.ModelDownload) -> bool:
    """Weights that ship at a fixed precision, such as LoRAs, VAEs, projectors and VADs."""
    text = f"{model.label} {model.destination}".lower()
    return any(word in text for word in AUXILIARY_WORDS)


def _quant_bits(quant: str | None) -> int | None:
    """Approximate weight bits per parameter for one quant label, or None when unknown."""
    if not quant:
        return None
    token = quant.upper()
    match = re.search(r"(?:IQ|Q)(\d)", token)
    if token.startswith("W4A8"):
        return 4
    if token.startswith("MXFP8") or token.startswith("NVFP4"):
        return 4 if token.startswith("NVFP4") else 8
    if match:
        return int(match.group(1))
    for prefix, bits in (("FP8", 8), ("INT8", 8), ("BF16", 16), ("FP16", 16), ("F16", 16), ("FP32", 32), ("F32", 32)):
        if token.startswith(prefix) or token == prefix:
            return bits
    return None


def _filename_quant(name: str) -> str | None:
    """Quant token carried in a filename or label."""
    match = QUANT_TOKEN.search(name)
    return match.group(1).upper() if match else None


def _gguf_quant(path: Path) -> str | None:
    """Quantization from GGUF general.file_type metadata when readable."""
    try:
        file_type = read_metadata(path).get("general.file_type")
    except (OSError, ValueError, struct.error):
        return None
    return FILE_TYPE_QUANTS.get(file_type) if isinstance(file_type, int) else None


def _safetensors_quant(path: Path) -> str | None:
    """Dominant tensor dtype from a safetensors header when the filename has no quant token."""
    try:
        with path.open("rb") as handle:
            (size,) = struct.unpack("<Q", handle.read(8))
            if size <= 0 or size > 20 * 1024 * 1024:
                return None
            header = json.loads(handle.read(size))
    except (OSError, ValueError, struct.error):
        return None
    if not isinstance(header, dict):
        return None
    dtypes = Counter(str(value.get("dtype")) for value in header.values() if isinstance(value, dict))
    if not dtypes:
        return None
    return SAFETENSORS_DTYPES.get(dtypes.most_common(1)[0][0])


def _detect_quant(model: model_cfg.ModelDownload) -> str | None:
    """Best quant label for one model: file metadata first, then filename, then tensor dtype."""
    name_quant = _filename_quant(model.path.name) or _filename_quant(model.label)
    if model.path.suffix.lower() == ".gguf":
        return _gguf_quant(model.path) or name_quant
    if name_quant:
        return name_quant
    if model.path.suffix.lower() == ".safetensors":
        return _safetensors_quant(model.path)
    return None


def _audit_rows(models: tuple[model_cfg.ModelDownload, ...], include_missing: bool) -> list[tuple[str, ...]]:
    """One audit row per model with status, quant, bits, size and suggestion."""
    rows: list[tuple[str, str, str, str, str, str, str]] = []
    for model in models:
        installed = model.path.is_file()
        if not installed and not include_missing:
            continue
        quant = _detect_quant(model) if installed else None
        bits = _quant_bits(quant)
        size = f"{model.path.stat().st_size / 1e9:.2f}" if installed else "-"
        if bits is None:
            status = "unknown"
        elif bits > 4 and _is_auxiliary(model):
            status = "aux"
        elif bits > 4:
            status = "HIGH"
        else:
            status = "ok"
        suggestion = "consider Q4" if status == "HIGH" else ""
        rows.append((status, model.label, model.category or "-", quant or "?", str(bits or "-"), size, suggestion))
    order = {"HIGH": 0, "aux": 1, "ok": 2, "unknown": 3}
    rows.sort(
        key=lambda row: (
            order[row[0]],
            -(int(row[4]) if row[4].isdigit() else 0),
            -(float(row[5]) if row[5] != "-" else 0.0),
        )
    )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--high-only", action="store_true", help="only show models above 4-bit quant")
    parser.add_argument("--all", action="store_true", help="include catalog entries whose file is missing")
    parser.add_argument("--group", help="only entries whose label starts with this group prefix")
    args = parser.parse_args(argv)
    models = catalog.load_catalog()
    if args.group:
        models = tuple(
            model for model in models if model.label == args.group or model.label.startswith(args.group + "/")
        )
    rows = _audit_rows(models, args.all)
    if args.high_only:
        rows = [row for row in rows if row[0] == "HIGH"]
    header = ("status", "label", "category", "quant", "bits", "size_GB", "note")
    high = sum(1 for row in rows if row[0] == "HIGH")
    aux = sum(1 for row in rows if row[0] == "aux")
    ok = sum(1 for row in rows if row[0] == "ok")
    unknown = sum(1 for row in rows if row[0] == "unknown")
    print(f"[INFO] quant audit: {len(rows)} installed, {high} high, {aux} aux, {ok} ok, {unknown} unknown")
    if not rows:
        print("[OK] no catalog models matched")
        return 0
    print(render_table([list(row) for row in rows], header))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
