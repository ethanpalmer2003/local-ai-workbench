"""Register or remove the workbench logon autostart for this operating system.

Linux writes a systemd user unit; Windows registers a logon task through schtasks.
The shared shell wrappers only call this module, so both systems run the same steps.
"""

import argparse
import subprocess
import time
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.platform.selection import IS_WINDOWS

TASK_NAME = "AI Workbench"
SERVICE_NAME = "ai-workbench.service"
WAIT_SECONDS = 120
MOUNT_RETRY_SECONDS = 10


def python_path(root: Path) -> Path:
    """The checkout venv interpreter the autostart entry starts."""
    if IS_WINDOWS:
        return root / ".venv" / "Scripts" / "python.exe"
    return root / ".venv" / "bin" / "python"


def systemd_unit(root: Path, data_dir: Path) -> str:
    """The systemd user unit that keeps the workbench running at logon."""
    python = python_path(root)
    lines = [
        "[Unit]",
        "Description=AI Workbench dashboard (loads nothing at startup)",
        "After=default.target",
        "StartLimitIntervalSec=0",
        "",
        "[Service]",
        "Type=simple",
        f"WorkingDirectory={root}",
        f"Environment=AI_DATA_DIR={data_dir}",
        f"ExecStartPre={python} -m scripts.tools.maintenance.workbench_autostart --wait-data",
        f"ExecStart={python} -m scripts.launchers.workbench --no-browser --host 0.0.0.0",
        "Restart=on-failure",
        "RestartSec=5",
        "KillMode=process",
        "",
        "[Install]",
        "WantedBy=default.target",
    ]
    return "\n".join(lines) + "\n"


def windows_task_command(root: Path) -> str:
    """The logon task command that runs the workbench hidden on Windows."""
    browser = root / "bat" / "windows" / "browser"
    hidden = browser / "launch_workbench_hidden.vbs"
    launcher = browser / "launch_workbench.bat"
    return f'wscript.exe //B //Nologo "{hidden}" "{launcher}" --no-browser --host 0.0.0.0'


def windows_create_args(root: Path) -> list[str]:
    """The schtasks call that registers the logon task."""
    return ["schtasks", "/create", "/f", "/tn", TASK_NAME, "/sc", "onlogon", "/tr", windows_task_command(root)]


def windows_delete_args() -> list[str]:
    """The schtasks call that removes the logon task."""
    return ["schtasks", "/delete", "/f", "/tn", TASK_NAME]


def unit_path() -> Path:
    """Where the Linux systemd user unit lives."""
    return Path.home() / ".config" / "systemd" / "user" / SERVICE_NAME


def data_volume_device(target: Path) -> Path | None:
    """The device node behind a data folder under /run/media/<user>/<volume>."""
    parts = target.parts
    if len(parts) < 5 or parts[:3] != ("/", "run", "media"):
        return None
    volume = parts[4]
    for kind in ("by-uuid", "by-label"):
        device = Path("/dev/disk") / kind / volume
        if device.exists():
            return device
    return None


def mount_data(target: Path) -> bool:
    """Mount the volume that owns the data folder when it is under /run/media and unmounted."""
    if target.is_dir():
        return True
    device = data_volume_device(target)
    if device is None:
        return False
    result = subprocess.run(
        ["udisksctl", "mount", "-b", str(device)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        print(f"[WARN] could not mount {device}: {result.stderr.strip()}", flush=True)
    return target.is_dir()


def wait_for_data(target: Path, seconds: int) -> bool:
    """Wait until the data folder exists; mount its volume when it lives under /run/media."""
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


def _run(command: list[str], *, required: bool = True) -> int:
    result = subprocess.run(command, check=False)
    if required and result.returncode != 0:
        raise SystemExit(result.returncode)
    return result.returncode


def enable(root: Path, data_dir: Path) -> int:
    """Register the logon autostart and start the workbench now."""
    if IS_WINDOWS:
        _run(windows_create_args(root))
        print("[OK] AI Workbench autostart registered for the next logon.")
        return 0
    unit = unit_path()
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text(systemd_unit(root, data_dir), encoding="utf-8")
    _run(["systemctl", "--user", "daemon-reload"])
    _run(["systemctl", "--user", "enable", "--now", SERVICE_NAME])
    print("[OK] AI Workbench autostart enabled.")
    return 0


def disable() -> int:
    """Remove the logon autostart; a running workbench keeps serving until stopped."""
    if IS_WINDOWS:
        _run(windows_delete_args())
        print("[OK] AI Workbench autostart removed. A running workbench keeps serving until stopped.")
        return 0
    _run(["systemctl", "--user", "disable", "--now", SERVICE_NAME], required=False)
    unit_path().unlink(missing_ok=True)
    _run(["systemctl", "--user", "daemon-reload"])
    print("[OK] AI Workbench autostart removed.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--off", action="store_true", help="remove the logon autostart")
    parser.add_argument("--wait-data", action="store_true", help="wait for the data folder, then exit")
    parser.add_argument("--wait-seconds", type=int, default=WAIT_SECONDS, help="how long --wait-data waits")
    args = parser.parse_args(argv)
    if args.wait_data:
        if wait_for_data(project_cfg.DATA_DIR, args.wait_seconds):
            return 0
        print(f"[FAIL] data folder missing after {args.wait_seconds}s: {project_cfg.DATA_DIR}")
        return 1
    if args.off:
        return disable()
    return enable(project_cfg.BASE_DIR, project_cfg.DATA_DIR)


if __name__ == "__main__":
    raise SystemExit(main())
