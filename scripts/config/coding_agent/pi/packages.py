"""One Pi package manifest shared by launchers, updater and the explicit sync command."""

import json
import os
import re
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent.pi import inventory
from scripts.shared.io import atomic

MANIFEST = Path(inventory.__file__)
INSTALL_NAME = "coding_agent/pi"
INSTALL_DIR = project_cfg.component(INSTALL_NAME).framework_dir
STATE_FILE = project_cfg.component(INSTALL_NAME).state_dir / "packages.json"
LEGACY_PACKAGES = ("pi-lsp-extension", "pi-lsp")
PACKAGE_NAME = re.compile(r"^(?:@[a-z0-9._-]+/)?[a-z0-9][a-z0-9._-]*$")


@dataclass(frozen=True)
class PiExtension:
    package: str
    enabled: bool
    cli_args: tuple[str, ...]
    environment: dict[str, str]
    group: str = "nonvisual"


def manifest(config: dict[str, Any] | None = None) -> dict[str, Any]:
    data = deepcopy(inventory.CONFIG if config is None else config)
    if not PACKAGE_NAME.fullmatch(data["core_package"]):
        raise ValueError("Invalid Pi core package name")
    return data


def extensions(include_disabled: bool = False, *, config: dict[str, Any] | None = None) -> tuple[PiExtension, ...]:
    data = manifest(config)
    result = []
    seen = {data["core_package"]}
    for entry in data["extensions"]:
        name = entry["package"]
        if not PACKAGE_NAME.fullmatch(name) or name in seen:
            raise ValueError(f"Invalid or duplicate Pi extension package: {name!r}")
        seen.add(name)
        args = entry.get("cli_args", [])
        environment = entry.get("environment", {})
        if not isinstance(args, list) or not isinstance(environment, dict):
            raise ValueError(f"Pi extension cli_args must be a list and environment an object: {name}")
        if not all(isinstance(arg, str) for arg in args) or not all(
            isinstance(value, str) for value in environment.values()
        ):
            raise ValueError(f"Pi extension arguments and environment must be strings: {name}")
        enabled = entry.get("enabled", True)
        group = entry.get("group", "nonvisual")
        if group not in ("visual", "nonvisual"):
            raise ValueError(f"Invalid Pi extension group: {name}")
        if not isinstance(enabled, bool):
            raise ValueError(f"Pi extension enabled must be true or false: {name}")
        if enabled or include_disabled:
            result.append(PiExtension(name, enabled, tuple(args), environment, group))
    return tuple(result)


def package_path(name: str, *, install_dir: Path | None = None) -> Path:
    if not PACKAGE_NAME.fullmatch(name):
        raise ValueError(f"Invalid Pi package name: {name!r}")
    root = INSTALL_DIR if install_dir is None else install_dir
    return root / "node_modules" / name


def package_paths(*, config: dict[str, Any] | None = None, install_dir: Path | None = None) -> tuple[Path, ...]:
    return tuple(package_path(extension.package, install_dir=install_dir) for extension in extensions(config=config))


def cli_args(*, config: dict[str, Any] | None = None) -> tuple[str, ...]:
    return tuple(arg for extension in extensions(config=config) for arg in extension.cli_args)


def local_extensions(*, config: dict[str, Any] | None = None, manifest_path: Path | None = None) -> tuple[Path, ...]:
    root = (MANIFEST if manifest_path is None else manifest_path).parent.resolve()
    paths = tuple((root / value).resolve() for value in manifest(config)["local_extensions"])
    if any(not path.is_relative_to(root) for path in paths):
        raise ValueError(f"Pi local extension paths must stay under {project_cfg.repo_relative(root)}")
    return paths


def managed_names(*, config: dict[str, Any] | None = None, state_file: Path | None = None) -> set[str]:
    source = STATE_FILE if state_file is None else state_file
    if source.is_file():
        state = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            raise ValueError("Expected a JSON object")
        previous = state.get("managed", [])
    else:
        previous = []
    names = {*LEGACY_PACKAGES, *previous, *(extension.package for extension in extensions(True, config=config))}
    return {name for name in names if PACKAGE_NAME.fullmatch(name) and name != manifest(config)["core_package"]}


def managed_package_reference(
    value: object, *, config: dict[str, Any] | None = None, state_file: Path | None = None
) -> bool:
    source = value.get("source", "") if isinstance(value, dict) else value
    if not isinstance(source, str):
        return False
    source = source.replace("\\", "/").rstrip("/")
    names = managed_names(config=config, state_file=state_file)
    return any(re.search(r"(?:^|/|npm:)" + re.escape(name) + r"(?:@[^/]*)?$", source) for name in names)


def _variables(
    inherited: dict[str, str],
    *,
    config_dir: Path | None = None,
    state_dir: Path | None = None,
    venv_dir: Path | None = None,
) -> dict[str, str]:
    return {
        "config_dir": (project_cfg.CONFIG_DIR if config_dir is None else config_dir).as_posix(),
        "state_dir": (project_cfg.FRAMEWORK_STATE_DIR if state_dir is None else state_dir).as_posix(),
        "venv": (project_cfg.VENV_DIR if venv_dir is None else venv_dir).as_posix(),
        "path_separator": os.pathsep,
        "PATH": inherited.get("PATH", ""),
    }


def environment(
    selected: tuple[Path, ...],
    inherited: dict[str, str],
    *,
    config: dict[str, Any] | None = None,
    install_dir: Path | None = None,
    config_dir: Path | None = None,
    state_dir: Path | None = None,
    venv_dir: Path | None = None,
) -> dict[str, str]:
    substitutions = _variables(inherited, config_dir=config_dir, state_dir=state_dir, venv_dir=venv_dir)
    selected_paths = {path.resolve() for path in selected}
    values = {}
    for extension in extensions(config=config):
        if package_path(extension.package, install_dir=install_dir).resolve() in selected_paths:
            values.update({name: value.format_map(substitutions) for name, value in extension.environment.items()})
    return values


def sync_settings(
    path: Path, selected: tuple[Path, ...], *, config: dict[str, Any] | None = None, state_file: Path | None = None
) -> None:
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    data["packages"] = [
        value
        for value in data.get("packages", [])
        if not managed_package_reference(value, config=config, state_file=state_file)
    ]
    data["packages"].extend(package.as_posix() for package in selected)
    atomic.write_text(path, json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    print(json.dumps(manifest()))
