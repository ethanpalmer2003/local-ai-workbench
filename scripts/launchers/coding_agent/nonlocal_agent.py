"""Launch a coding harness against nonlocal DeepSeek V4.1 Flash through OpenCode Go.

Goose and Codex receive an isolated workspace state home with provider config and the shared
guard hooks. OpenCode uses its existing desktop launcher and stored OpenCode Go sign-in.
"""

import argparse
import os
import subprocess

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_settings
from scripts.launchers import coding_clients
from scripts.launchers.coding_agent import opencode


def _api_key() -> str:
    value = os.environ.get(agent_settings.NONLOCAL_CODING_AGENT_KEY_ENV) or os.environ.get(
        agent_settings.NONLOCAL_CODING_AGENT_KEY_FALLBACK
    )
    if not value:
        raise RuntimeError(
            "OpenCode Go API key missing: set OPENCODE_API_KEY or OPENCODE_KEY in data/.env for nonlocal harnesses"
        )
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--harness",
        choices=("goose", "codex", "opencode"),
        required=True,
        help="Harness to run against nonlocal DeepSeek V4.1 Flash.",
    )
    parser.add_argument("client_args", nargs=argparse.REMAINDER, help="Client options after --.")
    args = parser.parse_args(argv)
    client_args = args.client_args[1:] if args.client_args[:1] == ["--"] else args.client_args
    if args.harness == "opencode":
        if client_args:
            parser.error("OpenCode launcher takes no extra arguments")
        return opencode.main([])
    key = _api_key()
    if args.harness == "goose":
        command, env = coding_clients.prepare_goose(
            agent_settings.NONLOCAL_CODING_AGENT_MODEL,
            agent_settings.NONLOCAL_CODING_AGENT_BASE_URL,
            key,
            client=agent_settings.GOOSE_CLIENT,
        )
    else:
        command, env = coding_clients.prepare_codex(
            agent_settings.NONLOCAL_CODING_AGENT_MODEL,
            agent_settings.NONLOCAL_CODING_AGENT_BASE_URL,
            agent_settings.NONLOCAL_CODING_AGENT_KEY_ENV,
            api_key=key,
            client=agent_settings.CODEX_CLIENT,
        )
    subprocess.run([*command, *client_args], cwd=project_cfg.BASE_DIR, env=env, check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
