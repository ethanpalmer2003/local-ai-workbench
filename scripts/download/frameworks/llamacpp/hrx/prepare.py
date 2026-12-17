"""Install the verified native Windows HRX runtime from its retained checkpoint."""

import argparse
import hashlib
import json
import shutil
from collections.abc import Callable
from pathlib import Path

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.shared import processes

CHECKPOINT_POINTER = project_cfg.component("llamacpp").state_dir / "hrx/latest-verified.json"


def verify_hashes(source: Path, hashes: dict[str, str]) -> None:
    for name, expected in hashes.items():
        with (source / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise RuntimeError(f"HRX checkpoint hash mismatch: {source / name}")


def install_runtime(
    source: Path,
    hashes: dict[str, str],
    checkpoint: Path,
    *,
    runtime: Path | None = None,
    pointer: Path | None = None,
    llama_running: Callable[[], bool] | None = None,
) -> None:
    check_running = processes.llama_server_running if llama_running is None else llama_running
    if check_running():
        raise RuntimeError("Stop the configured llama-server before installing the HRX checkpoint")
    target = base_cfg.LLAMACPP_BUILDS["hrx"].bin_dir if runtime is None else runtime
    marker = CHECKPOINT_POINTER if pointer is None else pointer
    verify_hashes(source, hashes)
    target.mkdir(parents=True, exist_ok=True)
    for name in hashes:
        shutil.copy2(source / name, target / name)
    verify_hashes(target, hashes)
    (target / "checkpoint.json").write_text(
        json.dumps({"checkpoint": str(checkpoint), "sha256": hashes}, indent=2) + "\n", encoding="utf-8"
    )
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps({"checkpoint": str(checkpoint)}) + "\n", encoding="utf-8")
    print(f"[OK] Installed verified HRX runtime: {target}")


def install_checkpoint(
    checkpoint: Path,
    *,
    runtime: Path | None = None,
    pointer: Path | None = None,
    llama_running: Callable[[], bool] | None = None,
) -> None:
    hashes = json.loads((checkpoint / "artifacts/binaries.json").read_text(encoding="utf-8"))
    install_runtime(
        checkpoint / "temp/bin", hashes, checkpoint, runtime=runtime, pointer=pointer, llama_running=llama_running
    )


def restore_backup(
    backup: Path,
    *,
    runtime: Path | None = None,
    pointer: Path | None = None,
    llama_running: Callable[[], bool] | None = None,
) -> None:
    previous = json.loads((backup / "checkpoint.json").read_text(encoding="utf-8"))
    if not isinstance(previous, dict):
        raise ValueError("Expected a JSON object")
    install_runtime(
        backup,
        previous["sha256"],
        Path(previous["checkpoint"]),
        runtime=runtime,
        pointer=pointer,
        llama_running=llama_running,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, help="Restore this checkpoint instead of the current verified one")
    args = parser.parse_args()
    if args.checkpoint:
        checkpoint = args.checkpoint.resolve()
    else:
        marker = (
            CHECKPOINT_POINTER
            if CHECKPOINT_POINTER.exists()
            else base_cfg.LLAMACPP_BUILDS["hrx"].bin_dir / "checkpoint.json"
        )
        payload = json.loads(marker.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Expected a JSON object")
        checkpoint = Path(payload["checkpoint"])
    install_checkpoint(checkpoint)


if __name__ == "__main__":
    main()
