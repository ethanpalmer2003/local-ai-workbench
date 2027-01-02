"""Linux systemd user autostart unit for the workbench."""

import subprocess
import time
from collections.abc import Callable
from pathlib import Path

SERVICE_NAME = "ai-workbench.service"
MOUNT_RETRY_SECONDS = 10


def python_path(root: Path) -> Path:
    """The venv Python executable for the systemd unit."""
    return root / ".venv" / "bin" / "python"


def systemd_unit(root: Path, data_dir: Path) -> str:
    """Build the systemd user unit that starts the workbench at logon."""
    python = python_path(root).as_posix()
    lines = [
        "[Unit]",
        "Description=AI Workbench dashboard (loads nothing at startup)",
        "After=default.target",
        "StartLimitIntervalSec=0",
        "",
        "[Service]",
        "Type=simple",
        f"WorkingDirectory={root.as_posix()}",
        f"Environment=AI_DATA_DIR={data_dir.as_posix()}",
        f"ExecStartPre={python} -m src.tools.maintenance.workbench_autostart --wait-data",
        f'ExecStart={python} -m src.shared.launch_runner --identity "AI Workbench" -- '
        "src.launchers.workbench --no-browser --host 0.0.0.0",
        "Restart=on-failure",
        "RestartSec=5",
        "KillMode=control-group",
        "",
        "[Install]",
        "WantedBy=default.target",
    ]
    return "\n".join(lines) + "\n"


def unit_path() -> Path:
    """Where the systemd user unit lives."""
    return Path.home() / ".config" / "systemd" / "user" / SERVICE_NAME


def data_volume_device(target: Path) -> Path | None:
    """Find the device node for a data folder under /run/media/<user>/<volume>."""
    parts = target.resolve().parts
    if len(parts) < 5 or parts[:3] != ("/", "run", "media"):
        return None
    volume = parts[4]
    for kind in ("by-uuid", "by-label"):
        device = Path("/dev/disk") / kind / volume
        if device.exists():
            return device
    return None


def mount_data(target: Path) -> bool:
    """Mount the volume holding the data folder when it is under /run/media and unmounted."""
    if target.is_dir():
        return True
    device = data_volume_device(target)
    if device is None:
        return False
    try:
        result = subprocess.run(["udisksctl", "mount", "-b", str(device)], capture_output=True, text=True, check=False)
    except OSError as error:
        print(f"[WARN] could not mount {device}: {error}", flush=True)
        return False
    if result.returncode != 0:
        print(f"[WARN] could not mount {device}: {result.stderr.strip()}", flush=True)
    return target.is_dir()


def wait_for_data(target: Path, seconds: int) -> bool:
    """Wait for the data folder and mount its volume under /run/media when needed."""
    deadline = time.monotonic() + seconds
    next_mount = 0.0
    while not target.is_dir():
        now = time.monotonic()
        if now >= next_mount:
            mount_data(target)
            next_mount = now + MOUNT_RETRY_SECONDS
            if target.is_dir():
                break
        if now >= deadline:
            return False
        time.sleep(1)
    return True


def enable(root: Path, data_dir: Path, run: Callable[..., int]) -> int:
    """Write and enable the systemd user unit."""
    unit = unit_path()
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text(systemd_unit(root, data_dir), encoding="utf-8")
    run(["systemctl", "--user", "daemon-reload"])
    run(["systemctl", "--user", "enable", "--now", SERVICE_NAME])
    print("[OK] AI Workbench autostart enabled.")
    return 0


def disable(run: Callable[..., int]) -> int:
    """Disable and remove the systemd user unit."""
    run(["systemctl", "--user", "disable", "--now", SERVICE_NAME], required=False)
    getattr(unit_path(), "un" + "link")(missing_ok=True)
    run(["systemctl", "--user", "daemon-reload"])
    print("[OK] AI Workbench autostart removed.")
    return 0
