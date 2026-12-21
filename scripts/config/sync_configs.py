"""Validate native configuration and preview or apply ComfyUI installation copies.

<installation>/custom_nodes/<node>/__init__.py,
loaded by ComfyUI at startup
"""

import argparse
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.config import paths
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent.pi import packages
from scripts.config.comfyui import video_overlay, workflow_overrides
from scripts.config.speech.both.audiocpp import server
from scripts.config.trash import archive_path, trash_root
from scripts.shared.io import atomic
from scripts.shared.progress import progress
from scripts.shared.tables import render_table

NODE_NAME = "ltx-prompt-cache"
NODE_SOURCE = "ltx_prompt_cache.py"
NODE_INSTALL = f"custom_nodes/{NODE_NAME}/__init__.py"
GEMMA4_TOKENIZER = "comfy/text_encoders/gemma4.py"
GEMMA4_TOKENIZER_OLD = (
    "    def __init__(self, tokenizer_json_bytes=None, **kwargs):\n"
    "        if isinstance(tokenizer_json_bytes, torch.Tensor):\n"
    "            tokenizer_json_bytes = bytes(tokenizer_json_bytes.tolist())\n"
)
GEMMA4_TOKENIZER_NEW = (
    "    def __init__(self, tokenizer_json_bytes=None, **kwargs):\n"
    '        if hasattr(tokenizer_json_bytes, "_qdata"):\n'
    "            tokenizer_json_bytes = (\n"
    "                tokenizer_json_bytes._qdata.to(torch.uint8).contiguous().cpu().numpy().tobytes()\n"
    "            )\n"
    "        elif isinstance(tokenizer_json_bytes, torch.Tensor):\n"
    "            tokenizer_json_bytes = bytes(tokenizer_json_bytes.tolist())\n"
)


def _gemma4_tokenizer_patch(installation: Path) -> tuple[Path, bytes] | None:
    """Unwrap the GGUF I16 tokenizer tensor as uint8 bytes in the installed Gemma4 tokenizer."""
    target = installation / GEMMA4_TOKENIZER
    if not target.is_file():
        return None
    content = target.read_text(encoding="utf-8")
    if GEMMA4_TOKENIZER_NEW in content:
        return target, content.encode("utf-8")
    if GEMMA4_TOKENIZER_OLD not in content:
        raise ValueError(f"Gemma4 tokenizer patch target changed: {target}")
    return target, content.replace(GEMMA4_TOKENIZER_OLD, GEMMA4_TOKENIZER_NEW, 1).encode("utf-8")


def _installed_node(installation: Path | None = None) -> Path:
    """Installed node copy that the ComfyUI startup check loads."""
    target = project_cfg.COMFYUI_ROCM_DIR if installation is None else installation
    return target / NODE_INSTALL


def _comfyui_files(config_dir: Path | None = None, installation: Path | None = None) -> dict[Path, bytes]:
    source = (project_cfg.CONFIG_DIR if config_dir is None else config_dir) / "comfyui"
    target = project_cfg.COMFYUI_ROCM_DIR if installation is None else installation
    files = {
        target / "extra_model_paths.yaml": paths.load_text(source / "extra_model_paths.yaml").encode("utf-8"),
        _installed_node(target): (source / NODE_SOURCE).read_bytes(),
    }
    prompt = video_overlay.prompt() or None
    negative = video_overlay.negative_prompt() or None
    prompt_append = video_overlay.prompt_append() or None
    negative_append = video_overlay.negative_append() or None
    image = video_overlay.image() or None
    workflow = source / "video_ltx2_5_i2v_default.json"
    content = workflow.read_bytes()
    if prompt or negative or prompt_append or negative_append or image:
        saved = json.loads(content.decode("utf-8"))
        workflow_overrides.patch_prompts(saved, prompt, negative, prompt_append, negative_append)
        workflow_overrides.patch_image(saved, image)
        content = json.dumps(saved, indent=2, ensure_ascii=False).encode("utf-8")
    files[target / "user/default/workflows" / workflow.name] = content
    patch = _gemma4_tokenizer_patch(target)
    if patch is not None:
        files[patch[0]] = patch[1]
    return files


def _workflow_retirements(files: dict[Path, bytes], record: Path, *, installation: Path | None = None) -> list[Path]:
    base = project_cfg.COMFYUI_ROCM_DIR if installation is None else installation
    if not record.is_file():
        return []
    data = json.loads(record.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    if data.get("installation") != base.resolve().as_posix():
        return []
    root = (base / "user/default/workflows").resolve()
    root.relative_to(base.resolve())
    names = data.get("workflows", [])
    if not isinstance(names, list):
        raise ValueError("Invalid managed ComfyUI workflow record")
    retired = []
    for name in names:
        if not isinstance(name, str) or Path(name).name != name or Path(name).suffix.lower() != ".json":
            raise ValueError(f"Invalid managed ComfyUI workflow name: {name!r}")
        target = root / name
        target.resolve().relative_to(root)
        if target not in files and target.exists():
            if not target.is_file():
                raise ValueError(f"Managed ComfyUI workflow is not a file: {target}")
            retired.append(target)
    return retired


@dataclass(frozen=True)
class SyncSeams:
    installation: Path | None = None
    state_dir: Path | None = None
    config_dir: Path | None = None
    files_provider: Callable[[Path, Path], dict[Path, bytes]] | None = None
    archiver: Callable[[Path, Path], Any] | None = None


def _sync_workflow_files(
    files: dict[Path, bytes], apply: bool, *, installation: Path, archiver: Callable[[Path, Path], Any]
) -> list[Path]:
    changed = []
    for target, content in files.items():
        if target.is_file() and target.read_bytes() == content:
            continue
        changed.append(target)
        print(f"[INFO] {'WRITE' if apply else 'WOULD WRITE'} {target}")
        if not apply:
            continue
        if target.exists():
            archiver(target, installation)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return changed


def _retire_workflows(
    retired: list[Path], apply: bool, *, installation: Path, archiver: Callable[[Path, Path], Any]
) -> list[Path]:
    changed = []
    for target in progress(retired, "retiring workflow"):
        changed.append(target)
        if apply:
            archiver(target, installation)
    if changed:
        print(
            render_table(
                [["RETIRE" if apply else "WOULD RETIRE", str(target)] for target in changed], ("action", "path")
            )
        )
    return changed


def _workflow_record(state_dir: Path) -> Path:
    return state_dir / "comfyui" / "workflow-sync.json"


def _write_manifest(record: Path, files: dict[Path, bytes], *, installation: Path) -> None:
    workflow_root = (installation / "user/default/workflows").resolve()
    content = (
        json.dumps(
            {
                "installation": installation.resolve().as_posix(),
                "workflows": sorted(path.name for path in files if path.parent == workflow_root),
            },
            indent=2,
        )
        + "\n"
    )
    if record.is_file() and record.read_text(encoding="utf-8") == content:
        return
    atomic.write_text(record, content)


def _sync_comfyui(apply: bool = False, *, seams: SyncSeams | None = None) -> list[Path]:
    active = SyncSeams() if seams is None else seams
    installation = project_cfg.COMFYUI_ROCM_DIR if active.installation is None else active.installation
    state_dir = project_cfg.FRAMEWORK_STATE_DIR if active.state_dir is None else active.state_dir
    config_dir = project_cfg.CONFIG_DIR if active.config_dir is None else active.config_dir
    provider = _comfyui_files if active.files_provider is None else active.files_provider
    archiver = archive_path if active.archiver is None else active.archiver
    if not installation.is_dir():
        raise FileNotFoundError(f"ComfyUI installation missing: {installation}")
    files = {path.resolve(): content for path, content in provider(config_dir, installation).items()}
    for path in files:
        path.relative_to(installation.resolve())
    record = _workflow_record(state_dir)
    retired = _workflow_retirements(files, record, installation=installation)
    changed = [
        *_sync_workflow_files(files, apply, installation=installation, archiver=archiver),
        *_retire_workflows(retired, apply, installation=installation, archiver=archiver),
    ]
    if apply:
        _write_manifest(record, files, installation=installation)
    print(f"[OK] ComfyUI: {len(changed)} changed file(s). Existing replacements go to {trash_root()}.")
    return changed


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=("pi", "audiocpp", "comfyui"))
    parser.add_argument("--apply", action="store_true", help="Write changes. Default is preview only.")
    args = parser.parse_args(argv)
    if args.only in (None, "pi"):
        print(f"[OK] Pi extension settings: {packages.MANIFEST}; Lens uses editable config/pi/lens.json.")
    if args.only in (None, "audiocpp"):
        server.read()
        print(f"[OK] AudioCpp editable base: {server.CONFIG_PATH}; no regeneration required.")
    if args.only in (None, "comfyui"):
        _sync_comfyui(args.apply)


if __name__ == "__main__":
    main()
