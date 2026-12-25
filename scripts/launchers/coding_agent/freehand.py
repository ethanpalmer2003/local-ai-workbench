"""Launch FreeHand Desktop with its state, provider route and guard hook rooted under C:\\AI."""

import argparse
import contextlib
import ctypes
import subprocess

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_settings
from scripts.launchers import coding_clients


def _show_error(message: str) -> None:
    print(message)
    with contextlib.suppress(Exception):
        ctypes.windll.user32.MessageBoxW(0, message, "FreeHand launcher", 0x10)


def main(argv: list[str] | None = None, *, extra_env: dict[str, str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    route = agent_settings.NONLOCAL_CODING_AGENT
    extra = {} if extra_env is None else dict(extra_env)
    key = extra.get(route.provider.key_env) or route.api_key()
    command, env = coding_clients.prepare_freehand(
        route.provider,
        api_key=key,
        providers=tuple(agent_settings.NONLOCAL_PROVIDERS.values()),
        client=agent_settings.FREEHAND_CLIENT,
    )
    env.update(extra)
    env[route.provider.key_env] = key
    exe = agent_settings.FREEHAND_CLIENT.exe
    if not exe.is_file():
        _show_error(
            f"FreeHand Desktop is not built at {exe}. "
            "Build it with: bat/windows/build_frameworks.bat --build --only freehand"
        )
        return 1
    subprocess.Popen(command, cwd=str(project_cfg.BASE_DIR), env=env, close_fds=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
