"""Compare installed model weights with maintained runtime configuration and download sources.

Catalog destinations own audit coverage, including split/shared model storage.
"""

import argparse
import json
import os
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.llamacpp.profiles import LLAMACPP_PROFILES
from scripts.config.models import api as model_cfg
from scripts.config.models import packages as model_packages
from scripts.config.speech.asr.file_profiles import ASR_FILE_PROFILES
from scripts.config.speech.both.audiocpp import server as audio_cfg
from scripts.config.strata import connections
from scripts.download.models import download_catalog as download
from scripts.shared.io.staleness import content_digest
from scripts.shared.tables import render_grouped_table

MODEL_SUFFIXES = {".gguf", ".safetensors", ".ckpt", ".pt", ".pth", ".onnx", ".bin"}
MODEL_ROOTS = {row.group: project_cfg.component(row.group).models_dir for row in model_cfg.MODELS}
MODEL_ROOTS.update(
    {key: project_cfg.component(key).models_dir / subdir for key, subdir in project_cfg.MODEL_DISCOVERY_SUBDIRS.items()}
)
SOURCE_SUFFIXES = {".py", ".json", ".yaml", ".yml", ".ini", ".kcpps", ".jinja", ".jinja2"}
EXCLUDED_PARTS = {".cache", ".git", ".venv", "__pycache__", "old", "retired", "state", "tests"}


@dataclass(frozen=True)
class ModelReference:
    path: Path
    source: str
    required: bool = True


@dataclass
class ModelSyncReport:
    roots: dict[str, str]
    installed_count: int
    missing: dict[str, list[str]]
    unreferenced: list[str]
    catalog_only: list[str]
    unavailable_roots: list[str]
    duplicates: list[list[str]]

    @property
    def in_sync(self) -> bool:
        return not (self.missing or self.unreferenced or self.unavailable_roots or self.duplicates)


def source_files() -> list[Path]:
    files = []
    for folder, directories, names in os.walk(project_cfg.SCRIPTS_DIR):
        directories[:] = [
            name for name in directories if name not in EXCLUDED_PARTS and not name.startswith("videogen-config-")
        ]
        files.extend(Path(folder) / name for name in names if Path(name).suffix.lower() in SOURCE_SUFFIXES)
    return sorted(files)


def _workflow_references() -> list[ModelReference]:
    categories = {"vae": "vae", "clip": "clip", "unet": "unet", "lora": "lora", "upscale": "latent_upscale_models"}
    references = []
    for file in sorted((project_cfg.component("comfyui").config_dir / "workflows").glob("*.json")):
        workflow = json.loads(file.read_text(encoding="utf-8"))
        if not isinstance(workflow, dict):
            raise ValueError("Expected a JSON object")
        for node in workflow.get("nodes", []):
            category = next((folder for word, folder in categories.items() if word in node["type"].lower()), None)
            if not category:
                continue
            for value in node.get("widgets_values", []):
                if isinstance(value, str) and Path(value).suffix.lower() in MODEL_SUFFIXES:
                    path = project_cfg.VIDEOGEN_MODELS_DIR / category / value.replace("\\", "/")
                    references.append(
                        ModelReference(path, f"{file.relative_to(project_cfg.BASE_DIR)}:node {node['id']}")
                    )
    return references


def runtime_references() -> list[ModelReference]:
    references = [
        ModelReference(path, f"KOBOLDCPP_MODELS[{name}]") for name, path in speech_cfg.KOBOLDCPP_MODELS.items()
    ]
    references += [
        ModelReference(model_cfg.path(label), f"ASR_FILE_PROFILES[{name}]:{label}")
        for name, profile in ASR_FILE_PROFILES.items()
        for label in profile.models
    ]
    references.append(ModelReference(speech_cfg.WHISPERCPP_ASR.model, "WHISPERCPP_ASR.model"))
    references += [
        ModelReference(speech_cfg.QWEN3_ASR.model, "QWEN3_ASR.model"),
        ModelReference(speech_cfg.QWEN3_ASR.mmproj, "QWEN3_ASR.mmproj"),
        ModelReference(speech_cfg.LLAMACPP_COHERE_ASR.model, "LLAMACPP_COHERE_ASR.model"),
        ModelReference(speech_cfg.LLAMACPP_COHERE_ASR.mmproj, "LLAMACPP_COHERE_ASR.mmproj"),
        ModelReference(speech_cfg.GEMMA_AUDIO_ASR.mmproj, "GEMMA_AUDIO_ASR.mmproj"),
        ModelReference(speech_cfg.PARAKEETCPP_ASR.model, "PARAKEETCPP_ASR.model"),
        ModelReference(speech_cfg.PARAKEETCPP_ASR.vad_model, "PARAKEETCPP_ASR.vad_model"),
    ]
    references += [ModelReference(Path(path), f"SDCPP_MODELS[{name}]") for name, path in base_cfg.SDCPP_MODELS.items()]
    for name, args in base_cfg.SDCPP_MODEL_ARGS.items():
        for key in ("diffusion-model", "llm", "llm_vision", "vae", "tokenizer"):
            if key in args:
                references.append(ModelReference(Path(str(args[key])), f"SDCPP_MODEL_ARGS[{name}].{key}"))
    references += [
        ModelReference(model_cfg.path(profile.model), f"LLAMACPP_PROFILES[{name}]")
        for name, profile in LLAMACPP_PROFILES.items()
    ]
    source = Path(base_cfg.AUDIOCPP_SERVER_ARGS["config"])
    for model in audio_cfg.read(source)["models"]:
        path = Path(model["path"])
        references.append(
            ModelReference(path if path.is_absolute() else source.parent / path, f"{source.name}:{model['id']}")
        )
    references += _workflow_references()
    return references


def catalog_references() -> list[ModelReference]:
    return [ModelReference(model.path, f"download catalog:{model.label}", False) for model in download.MODELS]


def strata_references() -> list[ModelReference]:
    """The app's live copy can retain old paths. The installed configuration covers the library."""
    try:
        saved = connections.saved_connections()
    except FileNotFoundError:
        return []
    references = []
    for connection in saved:
        if connection.config_path.parent.name == "native-instances":
            continue
        args = connection.config.get("args", [])
        paths = [value for value in args if Path(str(value)).suffix.lower() in MODEL_SUFFIXES]
        reader = (connection.config.get("vision") or {}).get("mmproj")
        if reader:
            paths.append(reader)
        for value in paths:
            path = Path(value)
            split = re.fullmatch(r"(.+)-00001-of-(\d{5})\.gguf", path.name, re.IGNORECASE)
            parts = [path]
            if split and 1 < int(split[2]) <= 256:
                parts = [
                    path.with_name(f"{split[1]}-{index:05d}-of-{split[2]}.gguf")
                    for index in range(1, int(split[2]) + 1)
                ]
            references += [ModelReference(part, f"Strata:{connection.config_path.name}") for part in parts]
    return references


def installed_model_files(roots: Mapping[str, Path]) -> set[Path]:
    """Canonical installed-weight scan shared by audit and metadata analysis."""
    component_roots = {project_cfg.component(key).models_dir.resolve() for key in project_cfg.COMPONENTS}
    installed: set[Path] = set()
    for root in roots.values():
        resolved_root = root.resolve()
        nested = [
            candidate
            for candidate in component_roots
            if candidate != resolved_root and candidate.is_relative_to(resolved_root)
        ]
        for path in root.rglob("*"):
            if (
                path.is_file()
                and path.suffix.lower() in MODEL_SUFFIXES
                and not EXCLUDED_PARTS.intersection(path.relative_to(root).parts)
                and not any(path.resolve().is_relative_to(candidate) for candidate in nested)
            ):
                installed.add(path.resolve())
    return installed


def _duplicate_model_files(paths: Iterable[Path]) -> list[list[str]]:
    """Installed model files with identical bytes, grouped and sorted by path."""
    by_size: dict[int, list[Path]] = defaultdict(list)
    for path in paths:
        try:
            by_size[path.stat().st_size].append(path)
        except OSError:
            continue
    groups: list[list[str]] = []
    for candidates in by_size.values():
        if len(candidates) < 2:
            continue
        by_digest: dict[str, list[Path]] = defaultdict(list)
        for path in candidates:
            try:
                by_digest[content_digest(path)].append(path)
            except OSError:
                continue
        groups.extend(sorted(str(path) for path in matches) for matches in by_digest.values() if len(matches) > 1)
    return sorted(groups)


def _audit_models(
    roots: Mapping[str, Path], references: Iterable[ModelReference], sources: Iterable[Path]
) -> ModelSyncReport:
    """a captured config may carry anything. An undecodable byte must not abort the audit."""
    roots = {group: path.resolve() for group, path in roots.items()}

    def in_roots(path: Path) -> bool:
        return any(path.is_relative_to(root) for root in roots.values())

    expected: dict[Path, list[str]] = defaultdict(list)
    cataloged = set()
    runtime = set()
    for reference in references:
        path = reference.path.resolve()
        if not in_roots(path):
            continue
        cataloged.add(path)
        if not reference.source.startswith("download catalog:"):
            runtime.add(path)
        if reference.required:
            expected[path].append(reference.source)
    installed = installed_model_files(roots)
    text = "\n".join(file.read_text(encoding="utf-8-sig", errors="replace").lower() for file in sources)
    tokens = re.findall(r"[^\s\"'<>:=,;{}\[\]()]+\.(?:gguf|safetensors|ckpt|pt|pth|onnx|bin)(?![\w.-])", text)
    names = {Path(token.replace("\\", "/")).name for token in tokens}
    unreferenced = sorted(str(path) for path in installed - cataloged if path.name.lower() not in names)
    return ModelSyncReport(
        roots={group: str(path) for group, path in roots.items()},
        installed_count=len(installed),
        missing={str(path): sorted(set(owners)) for path, owners in sorted(expected.items()) if not path.is_file()},
        unreferenced=unreferenced,
        catalog_only=sorted(str(path) for path in (installed & cataloged) - runtime),
        unavailable_roots=[str(path) for path in roots.values() if not path.is_dir()],
        duplicates=_duplicate_model_files(installed),
    )


def _check_model_sync(groups: Sequence[str] | None = None) -> ModelSyncReport:
    roots = {
        name: path
        for name, path in MODEL_ROOTS.items()
        if not groups or any(name == group or name.startswith(group + "/") for group in groups)
    }
    references = [*runtime_references(), *catalog_references()]
    if "strata" in roots:
        references += strata_references()
    return _audit_models(roots, references, source_files())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    groups = set(MODEL_ROOTS) | {name.split("/")[0] for name in MODEL_ROOTS}
    parser.add_argument("--group", nargs="+", choices=sorted(groups), help="Limit model folders")
    parser.add_argument("--json", action="store_true", help="Print the complete machine-readable report")
    parser.add_argument(
        "--catalog-only", action="store_true", help="Also list installed files with no runtime registration"
    )
    args = parser.parse_args(argv)
    try:
        model_packages.validate_packages()
    except ValueError as error:
        print(f"[FAIL] package metadata: {error}")
        return 1
    report = _check_model_sync(args.group)
    if args.json:
        print(json.dumps({**asdict(report), "in_sync": report.in_sync}, indent=2))
    else:
        print(
            f"[{'OK' if report.in_sync else 'WARN'}] {report.installed_count} model files checked; "
            f"{len(report.missing)} missing, {len(report.unreferenced)} unreferenced, "
            f"{len(report.catalog_only)} cataloged without a runtime registration, "
            f"{len(report.duplicates)} duplicate group(s)."
        )
        groups = [
            ("unavailable model folders", [[path, ""] for path in report.unavailable_roots]),
            ("missing", [[path, ", ".join(owners)] for path, owners in report.missing.items()]),
            ("unreferenced", [[path, ""] for path in report.unreferenced]),
            (
                "duplicates",
                [
                    [path, "same bytes as " + ", ".join(other for other in group if other != path)]
                    for group in report.duplicates
                    for path in group
                ],
            ),
        ]
        if args.catalog_only:
            groups.append(("cataloged, no runtime registration", [[path, ""] for path in report.catalog_only]))
        present = [(title, rows) for title, rows in groups if rows]
        if present:
            print(render_grouped_table(present, ("path", "referenced by")))
    return 0 if report.in_sync else 1


if __name__ == "__main__":
    raise SystemExit(main())
