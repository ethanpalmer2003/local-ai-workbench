"""Run a Paseo-managed coding provider with this repository's isolated settings."""

import argparse
import subprocess
import sys

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_settings
from scripts.launchers import coding_clients
from scripts.launchers.coding_agent import opencode

HARNESSES = ("goose", "codex", "opencode")


def _provider_command(harness: str, client_args: list[str]) -> tuple[list[str], dict[str, str]]:
    route = agent_settings.NONLOCAL_CODING_AGENT
    if harness == "goose":
        command, env = coding_clients.prepare_goose(
            route.model,
            route.provider.base_url,
            route.api_key(),
            headers=route.provider.goose_headers(),
            context_window=agent_settings.NONLOCAL_CONTEXT_WINDOW,
            client=agent_settings.GOOSE_CLIENT,
            nonlocal_route=True,
        )
        if client_args == ["acp", "--version"]:
            return [command[0], "--version"], env
        return [command[0], *client_args], env
    if harness == "codex":
        command, env = coding_clients.prepare_codex(
            route.model,
            route.provider.base_url,
            route.provider.key_env,
            api_key=route.api_key(),
            provider=route.provider.provider,
            provider_name=route.provider.label,
            client=agent_settings.CODEX_CLIENT,
        )
        return [*command, *client_args], env
    if harness == "opencode":
        exe = project_cfg.component("coding_agent/opencode").framework_dir / project_cfg.exe_name("opencode-cli")
        env = opencode.launch_environment()
        env[route.provider.key_env] = route.api_key()
        return [str(exe), *client_args], env
    raise ValueError(f"Unknown Paseo provider: {harness}")


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("harness", choices=HARNESSES)
    parser.add_argument("client_args", nargs=argparse.REMAINDER)
    return parser.parse_args(sys.argv[1:] if argv is None else argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    command, env = _provider_command(args.harness, args.client_args)
    return subprocess.run(command, env=env, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
