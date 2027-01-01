"""PolyStrata prebuilt release selection and shared installation for Windows and Linux."""

import json
import re
import shutil
from pathlib import Path

from src.config import project_config as project_cfg
from src.config.coding_agent import clients as coding_clients
from src.config.llamacpp.profiles import QWEN4_DEFAULTS
from src.config.models import api as model_api
from src.config.shared import contexts
from src.download.frameworks import update_shared as shared
from src.download.frameworks import update_types as cfg
from src.shared.platform import api as platform_api

_SPEC = platform_api.target_module("src.download.frameworks", "download_specs").OTHER


def polystrata_release(
    tool: cfg.ToolSpec, hooks: shared.UpdateHooks | None = None
) -> tuple[shared.Release, shared.Asset]:
    """Select the newest aged release carrying both the CLI archive and the HIP engine archive."""
    if tool.asset_pattern is None:
        raise shared.UpdateError(f"Tool {tool.name} is missing release configuration")
    try:
        engine_pattern = str(_SPEC["polystrata_engine"])
    except KeyError as error:
        raise shared.UpdateError(f"PolyStrata has no engine asset pattern for {platform_api.TARGET}") from error
    release, assets = shared.select_release_assets(tool, (tool.asset_pattern, engine_pattern), hooks=hooks)
    primary: shared.Asset = {**assets[0], "companions": list(assets[1:])}
    return release, primary


def _write_config(tree: Path, destination: Path) -> None:
    service = coding_clients.POLYSTRATA_SERVICE
    terminal = tree / "terminal"
    engine_root = destination / "terminal" / "engine-poly"
    pack = project_cfg.component("polystrata").models_dir / "packs" / "qwen4-ud-iq4_xs"
    model = model_api.path(QWEN4_DEFAULTS.model)
    ple_label = QWEN4_DEFAULTS.ple
    if not ple_label:
        raise shared.UpdateError("PolyStrata Qwen4 profile has no PLE model path")
    ple = model_api.path(ple_label)
    exe = destination / "terminal" / "engine-poly" / f"strata-poly{platform_api.EXECUTABLE_SUFFIX}"
    args = [
        "--model",
        str(model),
        "--max-context",
        str(contexts.REPO_WORK),
        "--expert-profile",
        str(pack / "expert-profile.txt"),
        "--ple-gguf",
        str(ple),
        "--kv",
        "q8_0",
        "--vram-reserve-mib",
        "1280",
        "--kv-whole",
    ]
    config = {
        "exe": str(exe),
        "args": args,
        "cwd": str(destination / "terminal"),
        "tokenizer": str(pack / "tokenizer"),
        "model_name": coding_clients.POLYSTRATA_MODEL_NAME,
        "display_name": "Qwen4-35B-A3B UD-IQ4_XS",
        "arch": "qwen4exp",
        "log": str(destination / "terminal" / Path(service.config_name).with_suffix(".log")),
        "lib_dirs": [str(engine_root / str(_SPEC["polystrata_lib_dir"]))],
        "port": service.port,
        "gpu": 0,
        "gpus_asked": True,
        "backend": "hip",
        "args_written": args,
    }
    config_path = terminal / service.config_name
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=1) + "\n", encoding="utf-8")


def install_polystrata(
    asset: shared.Asset,
    destination: Path,
    temporary: Path,
    exe_name: str,
    *,
    hooks: shared.UpdateHooks | None = None,
    frameworks_dir: Path | None = None,
    base_dir: Path | None = None,
) -> None:
    """Extract the PolyStrata CLI and HIP engine archives and refresh the Qwen4 config."""
    if not exe_name:
        raise shared.UpdateError("PolyStrata installation needs a CLI executable path")
    try:
        engine_pattern = str(_SPEC["polystrata_engine"])
    except KeyError as error:
        raise shared.UpdateError(f"PolyStrata has no engine asset pattern for {platform_api.TARGET}") from error
    companions = asset.get("companions") or []
    engine = next((item for item in companions if re.search(engine_pattern, item["name"])), None)
    if engine is None:
        raise shared.UpdateError(f"PolyStrata release is missing its {platform_api.TARGET} HIP engine archive")
    main_staged, _main_archive = shared.stage_release_asset(asset, temporary, hooks=hooks, prefix="polystrata-main-")
    engine_staged, _engine_archive = shared.stage_release_asset(
        engine, temporary, hooks=hooks, prefix="polystrata-engine-"
    )
    tree = shared.locate_release_root(main_staged, exe_name)
    engine_name = Path(f"strata-poly{platform_api.EXECUTABLE_SUFFIX}")
    engine_root = shared.locate_release_root(engine_staged, engine_name.as_posix())
    engine_dir = tree / "terminal" / "engine-poly"
    shutil.copytree(engine_root, engine_dir)
    platform_api.make_executable(tree / exe_name, 0o755)
    platform_api.make_executable(engine_dir / engine_name, 0o755)
    _write_config(tree, destination.resolve())
    if hooks is not None and hooks.replace is not None:
        hooks.replace(tree, destination)
    elif frameworks_dir is None and base_dir is None:
        shared.replace_installation(tree, destination)
    else:
        shared.replace_installation(tree, destination, frameworks_dir=frameworks_dir, base_dir=base_dir)
