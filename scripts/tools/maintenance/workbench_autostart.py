"""Register or remove the workbench logon autostart for this operating system.

Linux writes a systemd user unit. Windows registers a logon task through schtasks.
The shared shell wrappers only call this module, so both systems run the same steps.
"""

import argparse
import subprocess
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.platform import api as platform_api
from scripts.shared.platform.linux import autostart as linux_autostart
from scripts.shared.platform.windows import autostart as windows_autostart

TASK_NAME = windows_autostart.TASK_NAME
SERVICE_NAME = linux_autostart.SERVICE_NAME
WAIT_SECONDS = 120
MOUNT_RETRY_SECONDS = linux_autostart.MOUNT_RETRY_SECONDS


def python_path(root: Path) -> Path:
    """The checkout venv interpreter the autostart entry starts."""
    return platform_api.autostart_python_path(root)


def systemd_unit(root: Path, data_dir: Path) -> str:
    """The systemd user unit that keeps the workbench running at logon."""
    return linux_autostart.systemd_unit(root, data_dir)


def windows_task_command(root: Path) -> str:
    """The logon task command that runs the workbench hidden on Windows."""
    return windows_autostart.task_command(root)


def windows_create_args(root: Path) -> list[str]:
    """The schtasks call that registers the logon task."""
    return windows_autostart.create_args(root)


def windows_delete_args() -> list[str]:
    """The schtasks call that removes the logon task."""
    return windows_autostart.delete_args()


def unit_path() -> Path:
    """Where the Linux systemd user unit lives."""
    return linux_autostart.unit_path()


def data_volume_device(target: Path) -> Path | None:
    """The device node behind a data folder under /run/media/<user>/<volume>."""
    return platform_api.autostart_data_volume_device(target)


def wait_for_data(target: Path, seconds: int) -> bool:
    """Wait until the data folder exists. mount its volume when it lives under /run/media."""
    return platform_api.autostart_wait_for_data(target, seconds)


def _run(command: list[str], *, required: bool = True) -> int:
    result = subprocess.run(command, check=False)
    if required and result.returncode != 0:
        raise SystemExit(result.returncode)
    return result.returncode


def enable(root: Path, data_dir: Path) -> int:
    """Register the logon autostart and start the workbench now."""
    return platform_api.autostart_enable(root, data_dir, _run)


def disable() -> int:
    """Remove the logon autostart. a running workbench keeps serving until stopped."""
    return platform_api.autostart_disable(_run)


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
