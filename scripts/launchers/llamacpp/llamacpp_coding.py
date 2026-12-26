import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_settings
from scripts.config.coding_agent import skills as skills_config
from scripts.config.coding_agent.pi import packages as pi_packages
from scripts.config.shared import contexts
from scripts.launchers import coding_clients
from scripts.launchers.llamacpp import llamacpp, llamacpp_proxy
from scripts.shared.io import atomic
from scripts.shared.platform import api as platform_api

type LocalClientSettings = (
    agent_settings.SharedStartupRequestCodingClientSettings | agent_settings.GooseStartupRequestClientSettings
)


def _previous_agent_dir(
    client: agent_settings.SharedStartupRequestCodingClientSettings, seed_dir: Path | None, env: dict[str, str]
) -> Path:
    if seed_dir is not None:
        return seed_dir
    if client is agent_settings.LITTLECODER_CLIENT and not env.get("PI_CODING_AGENT_DIR"):
        return agent_settings.PI_CLIENT.agent_dir
    return Path(env.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi" / "agent").expanduser()


def _seed_state(previous_dir: Path, agent_dir: Path) -> None:
    """seed persistent state once. Never overwrite newer local state."""
    for name in (
        "settings.json",
        "auth.json",
        "models.json",
        "keybindings.json",
        "little-coder-prompt-history.json",
        "sessions",
    ):
        source = previous_dir / name
        target = agent_dir / name
        if source.exists() and not target.exists():
            if source.is_dir():
                shutil.copytree(source, target)
            else:
                shutil.copy2(source, target)


def _install_extensions(agent_dir: Path, client: agent_settings.SharedStartupRequestCodingClientSettings) -> None:
    extension_dir = agent_dir / "extensions"
    extension_dir.mkdir(exist_ok=True)
    for source in client.extensions:
        shutil.copy2(source, extension_dir / source.name)


def _merge_settings(agent_dir: Path, client: agent_settings.SharedStartupRequestCodingClientSettings) -> None:
    settings_path = agent_dir / "settings.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
    if not isinstance(settings, dict):
        raise ValueError("Expected a JSON object")
    settings["packages"] = [
        value for value in settings.get("packages", []) if not pi_packages.managed_package_reference(value)
    ]
    for key, values in (
        ("packages", [path.as_posix() for path in client.packages]),
        ("defaultTools", [f"+{name}" for name in client.additional_tools]),
    ):
        entries = settings.setdefault(key, [])
        entries.extend(value for value in values if value not in entries)
    atomic.write_text(settings_path, json.dumps(settings, indent=2) + "\n")


def _probe_writes(agent_dir: Path, sessions_dir: Path) -> None:
    """exercise both settings-lock mkdir and session-file writes before loading the model.

    A default-mode probe keeps the Windows sandbox token able to write: TemporaryDirectory
    applies mode 0700, whose DACL excludes that restricted token.
    """
    for directory in (agent_dir, sessions_dir):
        probe = Path(directory) / f".write-probe-{os.getpid()}"
        probe.mkdir(exist_ok=True)
        try:
            (probe / "write-check").write_text("", encoding="utf-8")
        finally:
            shutil.rmtree(probe, ignore_errors=True)


def _export_env(
    client: agent_settings.SharedStartupRequestCodingClientSettings, agent_dir: Path, env: dict[str, str]
) -> dict[str, str]:
    env["PI_CODING_AGENT_DIR"] = str(agent_dir)
    env["AI_PROJECT_ROOT"] = str(project_cfg.BASE_DIR)
    env.update(pi_packages.environment(client.packages, env))
    if client is agent_settings.LITTLECODER_CLIENT:
        env["LITTLE_CODER_MODELS_FILE"] = str(agent_dir / "models.json")
    base_cfg.LAUNCH.temp_dir.mkdir(parents=True, exist_ok=True)
    env["TEMP"] = str(base_cfg.LAUNCH.temp_dir)
    env["TMP"] = str(base_cfg.LAUNCH.temp_dir)
    env["LLAMACPP_BASE_URL"] = base_cfg.llama_base_url()
    env[base_cfg.LLAMACPP_API_KEY_ENV] = base_cfg.LLAMACPP_API_KEY_NOOP
    allowed = [
        env.get("LITTLE_CODER_BASH_ALLOW", ""),
        project_cfg.VENV_PYTHON.as_posix(),
        "uv",
        platform_api.binary_lookup_command(),
        "sleep",
        platform_api.process_kill_command(),
        "cd",
    ]
    env["LITTLE_CODER_BASH_ALLOW"] = ",".join(prefix for prefix in allowed if prefix)
    return env


def prepare_pi_env(
    client: agent_settings.SharedStartupRequestCodingClientSettings | None = None,
    seed_dir: Path | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    client = agent_settings.PI_CLIENT if client is None else client
    source_env = os.environ if env is None else env
    child_env = dict(source_env)
    previous_dir = _previous_agent_dir(client, seed_dir, child_env)
    agent_dir = client.agent_dir
    agent_dir.mkdir(parents=True, exist_ok=True)
    if previous_dir.resolve() != agent_dir.resolve():
        _seed_state(previous_dir, agent_dir)

    sessions_dir = agent_dir / "sessions"
    sessions_dir.mkdir(exist_ok=True)
    if client.extensions:
        _install_extensions(agent_dir, client)
    if client.packages or client.additional_tools:
        _merge_settings(agent_dir, client)
    coding_clients.write_pi_mcp(agent_dir)
    skills_config.sync(agent_dir / "skills")
    _probe_writes(agent_dir, sessions_dir)
    return _export_env(client, agent_dir, child_env)


def pi_command(
    conf: llamacpp.LlamaConfig, client: agent_settings.SharedStartupRequestCodingClientSettings | None = None
) -> list[str]:
    """single-model server uses the compatible API, rather than Pi's router provider."""
    client = agent_settings.PI_CLIENT if client is None else client
    models_path = client.agent_dir / "models.json"
    models = json.loads(models_path.read_text(encoding="utf-8")) if models_path.exists() else {}
    if not isinstance(models, dict):
        raise ValueError("Expected a JSON object")
    models.setdefault("providers", {})["llamacpp"] = coding_clients.model_provider(conf)
    atomic.write_text(models_path, json.dumps(models, indent=2) + "\n")
    return [client.runtime_cmd, str(client.entry), *client.cli_args, "--provider", "llamacpp", "--model", conf.alias]


def _prepare_local_client(
    selected: str,
    conf: llamacpp.LlamaConfig,
    client: agent_settings.SharedStartupRequestCodingClientSettings,
    goose: agent_settings.GooseStartupRequestClientSettings,
) -> tuple[list[str] | None, dict[str, str] | None]:
    if selected == "ohmypi":
        return coding_clients.prepare_ohmypi(conf, client=client)
    if selected == "nanocoder":
        return coding_clients.prepare_nanocoder(conf, client=client)
    if selected == "goose":
        settings = {**conf.get_ini(), **conf.profile.extra_args}
        context_window = int(settings.get("ctx-size", str(contexts.REPO_WORK)))
        command, env = coding_clients.prepare_goose(
            conf.alias,
            coding_clients.model_provider(conf)["baseUrl"],
            base_cfg.LLAMACPP_API_KEY_NOOP,
            context_window=context_window,
            client=goose,
            desktop=True,
        )
        return command, env
    if selected == "none":
        return None, None
    return None, prepare_pi_env(client)


def main(
    default_client: str = agent_settings.DEFAULT_LOCAL_HARNESS,
    *,
    argv: list[str] | None = None,
    clients: Mapping[str, LocalClientSettings] | None = None,
    launch_fn: Callable[..., Any] | None = None,
    run_cmd: Callable[..., Any] | None = None,
    service: base_cfg.LlamacppStartupServiceSettings | None = None,
):
    """the proxy covers the model, so this only has to make sure it is up.

    the client's first request pulls
    the model in.
    """
    parser = argparse.ArgumentParser(description="Launch llama-server + coding client")
    parser.add_argument(
        "--client",
        choices=("little-coder", "pi", "oppi", "goose", "ohmypi", "nanocoder", "none"),
        default=default_client,
        help="Client to run after llama-server is up (none = server only).",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("client_args", nargs=argparse.REMAINDER, help="Client options after --.")
    llamacpp.add_config_args(parser)
    args = parser.parse_args(argv)
    tag = f"[{args.client}]"

    conf = llamacpp.config_from_args(args)

    if args.dry_run:
        print(" ".join(f'"{a}"' for a in conf.build_cmd(llamacpp.DRY_RUN_LOG_FILE)))
        return

    available_clients = (
        {
            "little-coder": agent_settings.LITTLECODER_CLIENT,
            "pi": agent_settings.PI_CLIENT,
            "oppi": agent_settings.OPPI_CLIENT,
            "goose": agent_settings.GOOSE_CLIENT,
            "ohmypi": agent_settings.OHMYPI_CLIENT,
            "nanocoder": agent_settings.NANOCODER_CLIENT,
        }
        if clients is None
        else clients
    )
    chosen = available_clients.get(args.client, agent_settings.PI_CLIENT)
    client = (
        chosen
        if isinstance(chosen, agent_settings.SharedStartupRequestCodingClientSettings)
        else agent_settings.PI_CLIENT
    )
    goose = (
        chosen if isinstance(chosen, agent_settings.GooseStartupRequestClientSettings) else agent_settings.GOOSE_CLIENT
    )
    selected = base_cfg.LLAMACPP_SERVICE if service is None else service
    cmd, env = _prepare_local_client(args.client, conf, client, goose)

    if selected.mode == base_cfg.ServiceMode.PROXY:
        if llamacpp_proxy.running():
            print(f"[INFO] {tag} llama.cpp proxy already up")
            if llamacpp.config_given(args):
                print(f"[INFO] {tag} server-config flags ignored; stop the proxy to relaunch it", file=sys.stderr)
        else:
            llamacpp_proxy.start(args)
    else:
        launch = llamacpp.launch if launch_fn is None else launch_fn
        launch(conf=conf)

    if env is None:
        print("\n[pi] --client none: server left running.")
        return

    model = conf.alias
    state = goose.home if args.client == "goose" else client.agent_dir
    print(f"[INFO] {tag} state: {state}")
    print(f"[INFO] {tag} client model ID: {model}")
    if cmd is None:
        if args.client in ("pi", "oppi"):
            cmd = pi_command(conf, client)
        else:
            agents_md = project_cfg.AGENTS_DIR / "AGENTS.md"
            cmd = [*pi_command(conf, client), "--append-system-prompt", str(agents_md)]

    client_args = args.client_args[1:] if args.client_args[:1] == ["--"] else args.client_args
    run = subprocess.run if run_cmd is None else run_cmd
    run([*cmd, *client_args], shell=False, cwd=project_cfg.BASE_DIR, env=env, check=True)


if __name__ == "__main__":
    main()
