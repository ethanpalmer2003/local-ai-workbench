"""Launch a coding harness against the configured nonlocal coding agent route.

Pi, Oppi, Goose and Codex receive an isolated workspace state home with provider config and the
shared guard hooks. OpenCode and FreeHand use their desktop launchers.
"""

import argparse
import subprocess

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_settings
from scripts.launchers import coding_clients
from scripts.launchers.coding_agent import freehand, opencode
from scripts.launchers.llamacpp import llamacpp_coding


def main(argv: list[str] | None = None) -> int:
    route = agent_settings.NONLOCAL_CODING_AGENT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--harness",
        choices=("pi", "oppi", "goose", "codex", "opencode", "freehand"),
        default=agent_settings.DEFAULT_NONLOCAL_HARNESS,
        help=f"Harness to run against {route.label} through {route.provider.label} (default: {agent_settings.DEFAULT_NONLOCAL_HARNESS}).",
    )
    parser.add_argument("client_args", nargs=argparse.REMAINDER, help="Client options after --.")
    args = parser.parse_args(argv)
    client_args = args.client_args[1:] if args.client_args[:1] == ["--"] else args.client_args
    if args.harness == "opencode":
        if client_args:
            parser.error("OpenCode launcher takes no extra arguments")
        extra = {**coding_clients.nonlocal_provider_env(), route.provider.key_env: route.api_key()}
        return opencode.main([], extra_env=extra)
    if args.harness == "freehand":
        if client_args:
            parser.error("FreeHand launcher takes no extra arguments")
        return freehand.main([], extra_env={route.provider.key_env: route.api_key()})
    key = route.api_key()
    if args.harness in ("pi", "oppi"):
        client = agent_settings.OPPI_CLIENT if args.harness == "oppi" else agent_settings.PI_CLIENT
        command = coding_clients.write_pi_provider(
            client,
            route.provider.provider,
            route.provider.base_url,
            route.provider.key_env,
            route.model,
            route.provider.model_label,
        )
        env = llamacpp_coding.prepare_pi_env(client)
        env[route.provider.key_env] = key
        subprocess.run([*command, *client_args], cwd=project_cfg.BASE_DIR, env=env, check=True)
        return 0
    if args.harness == "goose":
        command, env = coding_clients.prepare_goose(
            route.model,
            route.provider.base_url,
            key,
            headers=route.provider.goose_headers(),
            context_window=agent_settings.NONLOCAL_CONTEXT_WINDOW,
            client=agent_settings.GOOSE_CLIENT,
            desktop=True,
            nonlocal_route=True,
        )
        subprocess.Popen(command, cwd=project_cfg.BASE_DIR, env=env, close_fds=True)
        return 0
    command, env = coding_clients.prepare_codex(
        route.model,
        route.provider.base_url,
        route.provider.key_env,
        api_key=key,
        provider=route.provider.provider,
        provider_name=route.provider.label,
        client=agent_settings.CODEX_CLIENT,
    )
    subprocess.run([*command, *client_args], cwd=project_cfg.BASE_DIR, env=env, check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
