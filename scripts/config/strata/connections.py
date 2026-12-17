"""Read saved Strata model connections and materialize context-specific copies."""

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.config import paths
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_clients
from scripts.shared.io import atomic

LOCAL_API_KEY = "notanapikey"


def api_key_for(entry: dict[str, Any]) -> str:
    """The API key for one saved entry: environment override, entry value, then local placeholder."""
    return os.environ.get("STRATA_API_KEY") or str(entry.get("api_key") or LOCAL_API_KEY)


@dataclass
class StrataConnection:
    config_path: Path
    config: dict[str, Any]
    port: int
    api_key: str

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"


@dataclass(frozen=True)
class Discovery:
    home: Path | None = None
    local_appdata: str | None = None
    service_config: Path | None = None


def _config_entries(file: Path, data: dict[str, Any]) -> list[tuple[Path, dict[str, Any]]]:
    """One connection per entry: a merged file expands to generated per-model files in state."""
    if not isinstance(data.get("models"), dict):
        return [(file, data)]
    shared_value = data.get("shared")
    shared: dict[str, Any] = shared_value if isinstance(shared_value, dict) else {}
    entries = []
    for model_key, entry in data["models"].items():
        if not isinstance(entry, dict):
            continue
        merged: dict[str, Any] = dict(shared)
        merged.update(entry)
        merged.setdefault("api_key", LOCAL_API_KEY)
        generated = project_cfg.component("strata").generated_dir / "profiles" / f"{model_key}.json"
        text = json.dumps(merged, indent=1) + "\n"
        if not generated.is_file() or generated.read_text(encoding="utf-8") != text:
            atomic.write_text(generated, text)
        entries.append((generated, merged))
    return entries


def saved_connections(config_path: Path | None = None, *, discovery: Discovery | None = None) -> list[StrataConnection]:
    active = Discovery() if discovery is None else discovery
    service_config = (
        agent_clients.STRATA_SERVICE.config_path if active.service_config is None else active.service_config
    )
    if config_path is None and service_config.is_file():
        config_path = service_config
    home = Path.home() if active.home is None else active.home
    local_appdata = os.environ.get("LOCALAPPDATA") if active.local_appdata is None else active.local_appdata
    local_roots = {home / "AppData" / "Local"}
    if local_appdata:
        local_roots.add(Path(local_appdata))
    files = (
        [config_path]
        if config_path
        else [
            *sorted((home / ".strata" / "data" / "native-instances").glob("*.json")),
            *(
                local / "Strata" / "install" / f"strata-{agent_clients.STRATA_SERVICE.model}.json"
                for local in sorted(local_roots)
            ),
        ]
    )
    connections = []
    for file in files:
        if not file.is_file():
            if config_path:
                raise FileNotFoundError(f"Strata configuration not found: {file}")
            continue
        data = paths.load_json(file)
        for entry_path, entry in _config_entries(file, data):
            aliases = entry.get("aliases") or []
            if (
                not config_path
                and agent_clients.STRATA_SERVICE.model not in aliases
                and entry.get("model_name") != agent_clients.STRATA_SERVICE.model_name
            ):
                continue
            entry.setdefault("api_key", LOCAL_API_KEY)
            key = api_key_for(entry)
            connections.append(
                StrataConnection(entry_path, entry, int(entry.get("port") or agent_clients.STRATA_SERVICE.port), key)
            )
    if not connections:
        raise FileNotFoundError("No saved Strata model configuration. Prepare the model in Strata or pass --config.")
    return connections


def _set_context(args: list[str], context: int) -> None:
    """Set the value beside --max-context, appending the pair when the config omits it."""
    try:
        index = args.index("--max-context")
    except ValueError:
        args.extend(["--max-context", str(context)])
        return
    if index + 1 < len(args):
        args[index + 1] = str(context)
    else:
        args.append(str(context))


def with_context(connection: StrataConnection, context: int, folder: Path | None = None) -> StrataConnection:
    """Materialize the same config with only --max-context changed, never a second hand-edited JSON."""
    if context <= 0:
        raise ValueError("Strata context must be positive")
    args = list(connection.config.get("args") or [])
    _set_context(args, context)
    config = {**connection.config, "args": args}
    for key in ("args_written", "args_derived"):
        values = connection.config.get(key)
        if isinstance(values, list):
            updated = list(values)
            _set_context(updated, context)
            config[key] = updated
    log = config.get("log")
    if isinstance(log, str) and log:
        path = Path(log)
        config["log"] = str(path.with_name(f"{path.stem}-{context}{path.suffix}"))
    target_dir = folder or project_cfg.component("strata").generated_dir / "configs"
    target = target_dir / f"{connection.config_path.stem}-{context}.json"
    atomic.write_text(target, json.dumps(config, indent=1) + "\n")
    return StrataConnection(target, config, connection.port, connection.api_key)
