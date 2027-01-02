"""Windows logon autostart task for the workbench."""

import time
from collections.abc import Callable
from pathlib import Path

TASK_NAME = "AI Workbench"


def python_path(root: Path) -> Path:
    """The venv Python executable for the Windows logon task."""
    return root / ".venv" / "Scripts" / "python.exe"


def task_command(root: Path) -> str:
    """Build the hidden Windows logon task command for the workbench."""
    browser = root / "bin" / "windows" / "browser"
    hidden = browser / "launch_workbench_hidden.vbs"
    launcher = browser / "launch_workbench.bat"
    return f'wscript.exe //B //Nologo "{hidden}" "{launcher}" --no-browser --host 0.0.0.0'


def create_args(root: Path) -> list[str]:
    """Build the schtasks arguments that register the logon task."""
    return ["schtasks", "/create", "/f", "/tn", TASK_NAME, "/sc", "onlogon", "/tr", task_command(root)]


def delete_args() -> list[str]:
    """Build the schtasks arguments that remove the logon task."""
    return ["schtasks", "/delete", "/f", "/tn", TASK_NAME]


def data_volume_device(target: Path) -> Path | None:
    """Windows volumes are not mounted from a removable data drive alias."""
    _ = target
    return None


def mount_data(target: Path) -> bool:
    """Windows volumes are not mounted through the removable data alias."""
    return target.is_dir()


def wait_for_data(target: Path, seconds: int) -> bool:
    """Wait until the data folder exists."""
    deadline = time.monotonic() + seconds
    while not target.is_dir():
        if time.monotonic() >= deadline:
            return False
        time.sleep(1)
    return True


def enable(root: Path, data_dir: Path, run: Callable[..., int]) -> int:
    """Register the logon autostart."""
    _ = data_dir
    run(create_args(root))
    print("[OK] AI Workbench autostart registered for the next logon.")
    return 0


def disable(run: Callable[..., int]) -> int:
    """Remove the logon autostart."""
    run(delete_args())
    print("[OK] AI Workbench autostart removed.")
    print("[INFO] Running workbench keeps serving until stopped.")
    return 0
