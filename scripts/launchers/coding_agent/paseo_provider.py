"""Run a Paseo-managed coding provider with this repository's isolated settings."""

import argparse
import subprocess
import sys

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_settings
from scripts.launchers import coding_clients
from scripts.launchers.coding_agent import opencode

HARNESSES = ("goose", "codex", "opencode")


def provider_command(harness: str, client_args: list[str]) -> tuple[list[str], dict[str, str]]:
    if harness == "goose":
        command, env = coding_clients.prepare_goose(
            agent_settings.NONLOCAL_CODING_AGENT_MODEL,
            agent_settings.NONLOCAL_CODING_AGENT_BASE_URL,
            agent_settings.nonlocal_api_key(),
            client=agent_settings.GOOSE_CLIENT,
        )
        if client_args == ["acp", "--version"]:
            return [command[0], "--version"], env
        return [command[0], *client_args], env
    if harness == "codex":
        command, env = coding_clients.prepare_codex(
            agent_settings.NONLOCAL_CODING_AGENT_MODEL,
            agent_settings.NONLOCAL_CODING_AGENT_BASE_URL,
            agent_settings.NONLOCAL_CODING_AGENT_KEY_ENV,
            api_key=agent_settings.nonlocal_api_key(),
            client=agent_settings.CODEX_CLIENT,
        )
        return [*command, *client_args], env
    if harness == "opencode":
        exe = project_cfg.component("coding_agent/opencode").framework_dir / project_cfg.exe_name("opencode-cli")
        return [str(exe), *client_args], opencode.launch_environment()
    raise ValueError(f"Unknown Paseo provider: {harness}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("harness", choices=HARNESSES)
    parser.add_argument("client_args", nargs=argparse.REMAINDER)
    return parser.parse_args(sys.argv[1:] if argv is None else argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    command, env = provider_command(args.harness, args.client_args)
    return subprocess.run(command, env=env, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
