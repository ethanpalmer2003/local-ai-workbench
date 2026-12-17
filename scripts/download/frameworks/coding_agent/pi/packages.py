"""Preview or apply the Pi extension manifest without removing unrelated npm dependencies."""

import argparse
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent.pi import packages
from scripts.config.trash import archive_path
from scripts.download.frameworks.js_installs import install_exact
from scripts.download.frameworks.js_installs import remove as remove_packages
from scripts.shared.tables import render_grouped_table


def _installed_packages(install_dir: Path | None = None) -> set[str]:
    root = packages.INSTALL_DIR if install_dir is None else install_dir
    manifest = root / "package.json"
    if not manifest.is_file():
        return set()
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object")
    return set(payload.get("dependencies", {}))


def sync_plan(
    *, config: dict[str, Any] | None = None, install_dir: Path | None = None, state_file: Path | None = None
) -> tuple[list[str], list[str]]:
    desired = {extension.package for extension in packages.extensions(config=config)}
    installed = _installed_packages(install_dir)
    additions = sorted(
        name
        for name in desired
        if name not in installed
        or not (packages.package_path(name, install_dir=install_dir) / "package.json").is_file()
    )
    removals = sorted((packages.managed_names(config=config, state_file=state_file) - desired) & installed)
    return additions, removals


def _sync_local_extensions(*, state_dir: Path | None = None, state_file: Path | None = None) -> None:
    agent_root = project_cfg.component("coding_agent/pi").state_dir if state_dir is None else state_dir
    root = agent_root / "agent/extensions"
    root.mkdir(parents=True, exist_ok=True)
    source_state = packages.STATE_FILE if state_file is None else state_file
    previous = json.loads(source_state.read_text(encoding="utf-8")) if source_state.is_file() else {}
    if not isinstance(previous, dict):
        raise ValueError("Expected a JSON object")
    sources = packages.local_extensions()
    names = {source.name for source in sources}
    for name in previous.get("local_extensions", []):
        if name not in names:
            archive_path(root / name, root)
    for source in sources:
        shutil.copy2(source, root / source.name)


def sync(
    apply: bool = False,
    *,
    config: dict[str, Any] | None = None,
    install_dir: Path | None = None,
    state_file: Path | None = None,
    installer: Callable[..., None] | None = None,
    remover: Callable[..., None] | None = None,
) -> None:
    additions, removals = sync_plan(config=config, install_dir=install_dir, state_file=state_file)
    directory = packages.INSTALL_DIR if install_dir is None else install_dir
    state = packages.STATE_FILE if state_file is None else state_file
    print("Pi extension manifest: " + str(packages.MANIFEST))
    groups = [
        (group.capitalize(), [[item.package] for item in packages.extensions(config=config) if item.group == group])
        for group in ("visual", "nonvisual")
    ]
    print(render_grouped_table(groups, ("package",)))
    print("Install: " + (", ".join(additions) or "none"))
    print("Uninstall: " + (", ".join(removals) or "none"))
    if not apply:
        print("[NEXT] --sync applies package + settings")
        return
    install = install_exact if installer is None else installer
    remove = remove_packages if remover is None else remover
    if additions:
        install(directory, *additions)
    if removals:
        remove(directory, *removals)
    selected = packages.package_paths(config=config, install_dir=directory)
    for settings in (
        project_cfg.component("coding_agent/pi").state_dir / "agent/settings.json",
        directory / "settings.json",
    ):
        packages.sync_settings(settings, selected, config=config, state_file=state)
    _sync_local_extensions(state_file=state)
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(
        json.dumps(
            {
                "managed": [item.package for item in packages.extensions(config=config)],
                "local_extensions": [source.name for source in packages.local_extensions()],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print("[OK] Pi packages and active settings match the manifest.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sync",
        action="store_true",
        help="Install added packages, uninstall removed managed packages, and update active settings",
    )
    args = parser.parse_args(argv)
    sync(args.sync)


if __name__ == "__main__":
    main()
