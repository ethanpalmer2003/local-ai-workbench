"""Inspect and retire a Strata pack, and rebuild its MTP drafter from a source revision."""

import argparse
import hashlib
import json
import shutil
import subprocess
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.config import trash
from scripts.config.coding_agent import clients as agent_settings
from scripts.launchers import launch_util
from scripts.shared.cli import add_subcommands
from scripts.shared.progress import progress
from scripts.shared.section_output import emit_findings
from scripts.shared.tables import render_table

HUB_API = "https://huggingface.co/api/models"

STRATA_MODELS = project_cfg.component("strata").models_dir
PACKS = STRATA_MODELS / "packs"
MODELS = STRATA_MODELS / "models"


@dataclass(frozen=True)
class AdminSources:
    packs: Path | None = None
    models: Path | None = None
    facts: Callable[[], dict[str, Any]] | None = None
    folder: Callable[[str], Path | None] | None = None
    revision: Callable[[str], str] | None = None
    changed: Callable[[tuple[str, ...], str, str, str], tuple[str, ...]] | None = None
    control_dir: Path | None = None
    reference_finder: Callable[[str], tuple[Path, ...]] | None = None
    archive: Callable[[Path, Path], Path | None] | None = None
    base_dir: Path | None = None


def _checked(name: str) -> str:
    if not name or Path(name).name != name or name in (".", ".."):
        raise ValueError(f"Invalid pack name: {name!r}")
    return name


def _pack_dir(name: str, *, sources: AdminSources | None = None) -> Path:
    active = AdminSources() if sources is None else sources
    root = PACKS if active.packs is None else active.packs
    return root / _checked(name)


def _source_shards(name: str, *, sources: AdminSources | None = None) -> tuple[str, ...]:
    """The GGUF shard names the pack conversion records as its source."""
    manifest = _pack_dir(name, sources=sources) / "conversions.json"
    if not manifest.is_file():
        return ()
    try:
        payload = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Expected a JSON object")
    except (OSError, ValueError):
        return ()
    return tuple(str(item.get("name")) for item in payload.get("source_shards") or [] if item.get("name"))


def _model_dirs(name: str, *, sources: AdminSources | None = None) -> tuple[Path, ...]:
    """Model folders that hold any source shard, so split parts leave together."""
    active = AdminSources() if sources is None else sources
    models = MODELS if active.models is None else active.models
    shards = set(_source_shards(name, sources=active))
    if not shards or not models.is_dir():
        return ()
    folders = {path.parent for path in models.rglob("*.gguf") if path.name in shards}
    return tuple(sorted(folders))


def _references(name: str) -> tuple[Path, ...]:
    """Tracked JSON configs that still name the pack."""
    needle = f"packs/{_checked(name)}"
    return tuple(
        path
        for path in sorted(project_cfg.CONFIG_DIR.rglob("*.json"))
        if needle in path.read_text(encoding="utf-8", errors="replace")
    )


def _app_mtp(control: Path | None = None) -> dict[str, Any]:
    """The app's own MTP constants, read from its module so an app update moves them with it."""
    control = control or agent_settings.STRATA_SERVICE.control_dir
    python = control / "python" / project_cfg.exe_name("python")
    if not python.is_file():
        raise FileNotFoundError(f"Strata's bundled Python was not found: {python}")
    snippet = (
        "import json, sys; sys.path.insert(0, sys.argv[1]); "
        "from strata_control import qwen4_family as f; "
        "print(json.dumps({'revision': f.HF_REVISION, 'repo': f.MTP_REPO, "
        "'chain': list(f.GGUF_MTP_CHAIN), 'workdir': f.GGUF_MTP_WORKDIR, "
        "'packed': f.GGUF_MTP_PACKED, 'runtime': f.GGUF_MTP_RT}))"
    )
    done = subprocess.run([str(python), "-c", snippet, str(control)], capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


def _model_folder(name: str, *, sources: AdminSources | None = None) -> Path | None:
    folders = _model_dirs(name, sources=sources)
    return folders[0] if folders else None


def _runtime_state(folder: Path, runtime: str) -> dict[str, Any]:
    rt = folder / runtime
    source = rt / "source.json"
    built_from = json.loads(source.read_text(encoding="utf-8")) if source.is_file() else None
    return {
        "path": rt,
        "exists": (rt / "dense.bin").is_file(),
        "bytes": sum(path.stat().st_size for path in rt.glob("*.bin") if path.is_file()) if rt.is_dir() else 0,
        "built_from": built_from,
    }


def _hub_revision(repo: str) -> str:
    with urllib.request.urlopen(f"{HUB_API}/{repo}", timeout=30) as response:
        payload: dict[str, object] = json.load(response)
        if not isinstance(payload, dict):
            raise ValueError("Expected a JSON object")
    return str(payload["sha"])


def _hub_tree(repo: str, revision: str) -> dict[str, str]:
    """Each file at a revision, by its content id, so a moved pin and a changed file are different answers."""
    with urllib.request.urlopen(f"{HUB_API}/{repo}/tree/{revision}", timeout=60) as response:
        payload = json.load(response)
        if not isinstance(payload, list):
            raise ValueError("Expected a JSON array")
    return {str(item["path"]): str((item.get("lfs") or {}).get("oid") or item.get("oid") or "") for item in payload}


def _mtp_source_shards(work: Path) -> tuple[str, ...]:
    """The source shards the recorded MTP download names."""
    manifest = work / "mtp-local-work-manifest.json"
    if not manifest.is_file():
        return ()
    try:
        items = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            raise ValueError("Expected a JSON array")
    except (OSError, ValueError):
        return ()
    return tuple(sorted({str(item["shard"]) for item in items if item.get("shard")}))


def _changed_shards(shards: tuple[str, ...], repo: str, pinned: str, latest: str) -> tuple[str, ...]:
    if not shards or pinned == latest:
        return ()
    old = _hub_tree(repo, pinned)
    new = _hub_tree(repo, latest)
    return tuple(name for name in shards if old.get(name) != new.get(name))


def _command_mtp_check(name: str, *, sources: AdminSources | None = None) -> int:
    active = AdminSources() if sources is None else sources
    pack = _pack_dir(name, sources=active)
    folder_finder = _model_folder if active.folder is None else active.folder
    folder = folder_finder(name)
    if folder is None:
        print(f"[FAIL] No model folder holds the source shards of {name}; nothing to check.")
        return 1
    facts_for = _app_mtp if active.facts is None else active.facts
    revision_for = _hub_revision if active.revision is None else active.revision
    changed_for = _changed_shards if active.changed is None else active.changed
    facts = facts_for()
    state = _runtime_state(folder, facts["runtime"])
    recorded_from = state["built_from"] or {}
    shards = _mtp_source_shards(folder / facts["workdir"]) or tuple(recorded_from.get("shards") or ())
    pinned = str(facts["revision"])
    baseline = str(recorded_from.get("revision") or pinned)
    try:
        latest = revision_for(str(facts["repo"]))
        changed = changed_for(shards, str(facts["repo"]), baseline, latest)
    except OSError as error:
        latest, changed = None, ()
        print(f"[WARN] The Hub did not answer ({error}); showing the local and pinned state only.")
    recorded = recorded_from.get("revision") or "not recorded"
    rows = [
        ["pack", str(pack), "yes" if pack.is_dir() else "no"],
        ["model folder", str(folder), "yes"],
        ["drafter", str(state["path"]), f"{state['bytes']} bytes" if state["exists"] else "missing"],
        ["drafter built from", str(recorded), "recorded by refresh" if state["built_from"] else "unknown"],
        ["app pins", pinned, "the revision setup would build from"],
        ["latest revision", str(latest or "unknown"), "the Hub's head" if latest else "unreachable"],
        ["source shards", str(len(shards)), ", ".join(shards) or "-"],
        ["changed since the build", str(len(changed)), ", ".join(changed) or "-"],
    ]
    print(render_table(rows, ("item", "value", "state")))
    if latest is None or not state["exists"] or changed:
        print(f"\n[NEXT] rebuild drafter: strata_pack_admin refresh {name} --revision latest --apply")
        return 1
    if state["built_from"]:
        print("\n[OK] drafter: built from latest shards")
        return 0
    if latest != pinned:
        print("\n[OK] repo moved; MTP shards unchanged")
        return 0
    print("\n[OK] pin=hub latest; drafter=matches")
    return 0


def _page_hub(repo: str, revision: str) -> str:
    """The file address the app builds for the MTP chain."""
    return f"https://huggingface.co/{repo}/resolve/{revision}/"


def _refresh_steps(
    control: Path, facts: dict[str, Any], work: Path, staging: Path, repo_url: str
) -> list[tuple[str, list[str]]]:
    python = str(control / "python" / project_cfg.exe_name("python"))
    fetch, pack, make = (str(control / name) for name in facts["chain"])
    packed = str(work / facts["packed"])
    return [
        ("fetching the MTP tensors", [python, "-I", "-B", fetch, "fetch", "--out", str(work), "--repo", repo_url]),
        ("packing the MTP GGUF", [python, "-I", "-B", pack, "--src", str(work), "--experts", "q8_0", "--out", packed]),
        ("making the runtime", [python, "-I", "-B", make, "--gguf", packed, "--out", str(staging)]),
    ]


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _build_runtime(steps: list[tuple[str, list[str]]], staging: Path) -> int:
    for what, command in progress(steps, "build"):
        done = subprocess.run(command, check=False)
        if done.returncode != 0:
            print(f"\n[FAIL] {what} exited {done.returncode}; the installed drafter was not touched.")
            shutil.rmtree(staging, ignore_errors=True)
            return 1
    if not (staging / "dense.bin").is_file() or not (staging / "experts.bin").is_file():
        print("\n[FAIL] The build wrote no dense.bin or experts.bin; the installed drafter was not touched.")
        shutil.rmtree(staging, ignore_errors=True)
        return 1
    return 0


def _command_refresh(name: str, revision: str, apply: bool, *, sources: AdminSources | None = None) -> int:
    active = AdminSources() if sources is None else sources
    folder_finder = _model_folder if active.folder is None else active.folder
    folder = folder_finder(name)
    if folder is None:
        print(f"[FAIL] No model folder holds the source shards of {name}; nothing to refresh.")
        return 1
    facts_for = _app_mtp if active.facts is None else active.facts
    revision_for = _hub_revision if active.revision is None else active.revision
    facts = facts_for()
    control = agent_settings.STRATA_SERVICE.control_dir if active.control_dir is None else active.control_dir
    runtime = str(facts["runtime"])
    target = str(facts["revision"]) if revision == "pinned" else revision
    if target == "latest":
        target = revision_for(str(facts["repo"]))
    if len(target) != 40 or any(char not in "0123456789abcdef" for char in target):
        print(f"[FAIL] {revision!r} is not a revision sha, 'latest' or 'pinned'.")
        return 1
    old = _runtime_state(folder, runtime)
    work = folder / str(facts["workdir"])
    staging = folder / f"{runtime}.new"
    steps = _refresh_steps(control, facts, work, staging, _page_hub(str(facts["repo"]), target))
    rows = [
        ["model folder", str(folder), "yes"],
        ["drafter", str(old["path"]), f"{old['bytes']} bytes" if old["exists"] else "missing"],
        ["installed from", str((old["built_from"] or {}).get("revision") or "not recorded"), "-"],
        ["target revision", target, "fetch, pack, build"],
        *[["step", what, "run"] for what, _ in steps],
    ]
    print(render_table(rows, ("item", "value", "state")))
    if not apply:
        print(f"\n[NEXT] --apply rebuilds {old['path']}, trashes current")
        return 0
    if launch_util.backend_running(agent_settings.STRATA_SERVICE.port):
        print("\n[FAIL] A Strata backend is running; stop it before replacing its drafter.")
        return 1
    print()
    shutil.rmtree(staging, ignore_errors=True)
    if _build_runtime(steps, staging) != 0:
        return 1
    hashes = {part: _sha256_of(staging / part) for part in ("dense.bin", "experts.bin")}
    source = {
        "repo": facts["repo"],
        "revision": target,
        "shards": list(_mtp_source_shards(work)),
        "built": datetime.now(UTC).isoformat(timespec="seconds"),
        "sha256": hashes,
    }
    (staging / "source.json").write_text(json.dumps(source, indent=1) + "\n", encoding="utf-8")
    if old["path"].is_dir():
        destination = trash.archive_path(old["path"], project_cfg.BASE_DIR)
        print(f"[OK] old drafter -> {destination}")
    staging.rename(old["path"])
    shutil.rmtree(work, ignore_errors=True)
    print(f"[OK] {old['path']} rebuilt from {target}")
    print(render_table([[part, digest] for part, digest in hashes.items()], ("file", "sha256")))
    return 0


def _command_where(name: str) -> int:
    pack = _pack_dir(name)
    shards = _source_shards(name)
    folders = _model_dirs(name)
    found = _references(name)
    rows = [
        ["pack", str(pack), "yes" if pack.is_dir() else "no"],
        ["source shards", str(len(shards)), ", ".join(shards) or "-"],
        *[["model", str(folder), "yes" if folder.is_dir() else "no"] for folder in folders],
        *[["reference", str(path), "still names the pack"] for path in found],
    ]
    print(render_table(rows, ("kind", "path", "state")))
    return 1 if found else 0


def _command_remove(
    name: str, apply: bool, force: bool, include: list[Path], *, sources: AdminSources | None = None
) -> int:
    active = AdminSources() if sources is None else sources
    pack = _pack_dir(name, sources=active)
    targets = [pack, *_model_dirs(name, sources=active), *include]
    targets = [path for path in dict.fromkeys(targets) if path.exists()]
    reference_finder = _references if active.reference_finder is None else active.reference_finder
    archiver = trash.archive_path if active.archive is None else active.archive
    base_dir = project_cfg.BASE_DIR if active.base_dir is None else active.base_dir
    found = reference_finder(name)
    print(f"[INFO] Remove Strata pack {name}")
    if targets:
        print(render_table([[str(target)] for target in targets], ("move",)))
    if found and not force:
        print("\n[FAIL] Still referenced:")
        emit_findings([str(path) for path in found])
        print("[INFO] Update those configs or pass --force; nothing was moved.")
        return 1
    if not targets:
        print("  [WARN] No pack, model folder or include path exists; nothing to move.")
        return 0
    if not apply:
        print("\n[NEXT] --apply moves paths to trash")
        return 0
    for target in targets:
        destination = archiver(target, base_dir)
        if destination is not None:
            print(f"[OK] {target} -> {destination}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = add_subcommands(parser)
    where = sub.add_parser("where", help="Show the pack, its model folders and any config references")
    where.add_argument("name")
    remove = sub.add_parser("remove", help="Dry-run or move a pack, its model folders and extra paths to trash")
    remove.add_argument("name")
    remove.add_argument("--apply", action="store_true", help="Move the paths to trash")
    remove.add_argument("--force", action="store_true", help="Move even when a config still names the pack")
    remove.add_argument("--include", action="append", type=Path, default=[], help="Extra file or folder to move")
    check = sub.add_parser("mtp-check", help="Compare the built drafter with the app's pin and the Hub's latest")
    check.add_argument("name")
    refresh = sub.add_parser("refresh", help="Rebuild the MTP drafter from a source revision. Dry run by default.")
    refresh.add_argument("name")
    refresh.add_argument("--revision", default="latest", help="A revision sha, 'latest' (default) or 'pinned'")
    refresh.add_argument("--apply", action="store_true", help="Build the runtime and swap it in")
    args = parser.parse_args(argv)
    if args.command == "where":
        return _command_where(args.name)
    if args.command == "mtp-check":
        return _command_mtp_check(args.name)
    if args.command == "refresh":
        return _command_refresh(args.name, args.revision, args.apply)
    return _command_remove(args.name, args.apply, args.force, args.include)


if __name__ == "__main__":
    raise SystemExit(main())
