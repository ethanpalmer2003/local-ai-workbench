"""Run the local workbench dashboard."""

import sys

from scripts.config import launcher_base as base_cfg
from scripts.launchers.workbench.server import main

if __name__ == "__main__":
    if sys.argv[1:] == ["--launch-mode"]:
        print(base_cfg.WORKBENCH.launch_mode.value)
    else:
        raise SystemExit(main())
