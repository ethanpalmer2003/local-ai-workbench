"""Lazy llama.cpp proxy: covers the client port and starts llama-server on demand.

- Answers /health and /v1/models from every coding profile without loading weights
- The first request for a model starts that profile in a visible terminal, waits
  for readiness, then streams the reply untouched. A request for another profile
  closes the old terminal first
- Stops llama-server after `idle-timeout-s` with nothing in flight, giving VRAM back
what another launcher names to run this proxy as its own process
"""

import argparse
import json
import subprocess
import time
from collections.abc import Callable
from typing import Any, ClassVar

import requests

from scripts.config import launcher_base as base_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.llamacpp import profiles as llama_profiles
from scripts.launchers.launch_util import backend_running, launch_module
from scripts.launchers.llamacpp import llamacpp
from scripts.launchers.proxy_lazy import LazyBackend, LazyHandler, serve_lazy_proxy

TAG = "llamacpp-proxy"
POLYSTRATA_UNLOAD_WAIT_S = 90.0

MODULE = "scripts.launchers.llamacpp.llamacpp_proxy"
TITLE = "LlamaCpp Proxy"


class UnknownModelError(ValueError):
    """A request named a model that none of the configured profiles serves."""

    def __init__(self, model: str, available: list[str]) -> None:
        self.model = model
        self.available = available
        choices = ", ".join(available) or "none"
        super().__init__(f"Model '{model}' is not available; configured models: {choices}")


def running() -> bool:
    """True when a proxy already answers the client port."""
    return backend_running(int(base_cfg.LLAMACPP_SERVICE.port))


def start(
    args: argparse.Namespace,
    port: int | None = None,
    *,
    config_argv: Callable[[argparse.Namespace], list[str]] | None = None,
    launch: Callable[..., subprocess.Popen[Any]] | None = None,
) -> subprocess.Popen[Any]:
    """Run the hidden proxy with another launcher's server-config flags."""
    extra_args = (llamacpp.config_argv if config_argv is None else config_argv)(args)
    if port is not None:
        extra_args.extend(["--port", str(port)])
    if launch is not None:
        return launch(MODULE, TITLE, extra_args=extra_args)
    return launch_module(MODULE, TITLE, mode=base_cfg.ConsoleTerminalLaunchMode.MERGE, extra_args=extra_args)


def _coding_configs(args: argparse.Namespace, active: llamacpp.LlamaConfig, port: int) -> list[llamacpp.LlamaConfig]:
    """The active coding profile first, then every other distinct coding model alias."""
    configs = [active]
    seen = {active.alias.casefold()}
    for name in llama_profiles.LLAMACPP_PROFILES:
        if name == active.name:
            continue
        profile_args = argparse.Namespace(**{**vars(args), "ini_profile": name})
        conf = llamacpp.config_from_args(profile_args, port=port)
        key = conf.alias.casefold()
        if key in seen:
            continue
        seen.add(key)
        configs.append(conf)
    return configs


def _request_model(body: bytes) -> str | None:
    """The model id named by an OpenAI-style JSON request body, if any."""
    if not body:
        return None
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    model = payload.get("model")
    if not isinstance(model, str) or not model.strip():
        return None
    return model.strip()


class Backend(LazyBackend):
    """llama-server's lifecycle behind the proxy's client port."""

    def __init__(self, conf: llamacpp.LlamaConfig | list[llamacpp.LlamaConfig], idle_timeout_s: int) -> None:
        configs = [conf] if isinstance(conf, llamacpp.LlamaConfig) else list(conf)
        if not configs:
            raise ValueError("At least one llama.cpp profile is required")
        super().__init__(
            configs[0].port,
            idle_timeout_s,
            tag=TAG,
            name="llama-server",
            stopped_message="llama-server stopped",
            idle_message="unloading",
        )
        self._configs = tuple(configs)
        self._by_key: dict[str, llamacpp.LlamaConfig] = {}
        for item in self._configs:
            for key in (item.alias, item.name):
                self._by_key.setdefault(key.casefold(), item)
        self._current = self._configs[0]

    @property
    def conf(self) -> llamacpp.LlamaConfig:
        return self._current

    @property
    def model_ids(self) -> list[str]:
        return list(dict.fromkeys(item.alias for item in self._configs))

    def resolve(self, model: str | None) -> llamacpp.LlamaConfig:
        """Resolve a request's model id, or the active profile when omitted."""
        if not model:
            return self._configs[0]
        conf = self._by_key.get(model.casefold())
        if conf is None:
            raise UnknownModelError(model, self.model_ids)
        return conf

    def _load_profile(self, target: llamacpp.LlamaConfig, *, count_request: bool) -> None:
        """Start or switch to one profile. caller holds the lock."""
        while self.loaded and self._in_flight > 0 and self._current.alias.casefold() != target.alias.casefold():
            self._lock.wait()
        if self._current.alias.casefold() != target.alias.casefold():
            if self.loaded:
                self._stop()
            self._current = target
            self.port = target.port
        if not self.loaded:
            self._start()
        if count_request:
            self._in_flight += 1
        self._last_used = time.monotonic()

    def acquire(self, model: str | None = None) -> None:
        """Block until the requested profile's visible llama-server terminal is ready."""
        target = self.resolve(model)
        with self._lock:
            self._load_profile(target, count_request=True)

    def load_model(self, model: str | None = None) -> None:
        """Load one selected coding profile without counting an in-flight request."""
        target = self.resolve(model)
        with self._lock:
            self._load_profile(target, count_request=False)

    def health_extra(self) -> dict[str, Any]:
        return {"profile": self._current.name, "models": self.model_ids}

    def unload_extra(self) -> dict[str, Any]:
        return {"profile": self._current.name}

    def models_payload(self) -> dict[str, Any]:
        entries = [{"id": alias, "object": "model", "owned_by": "llamacpp"} for alias in self.model_ids]
        return {"object": "list", "data": entries}

    def _unload_polystrata(self) -> None:
        """Release PolyStrata's engine before llama.cpp takes the VRAM."""
        url = f"http://127.0.0.1:{coding_clients.POLYSTRATA_SERVICE.port}/v1/unload"
        try:
            response = requests.post(
                url, params={"wait": int(POLYSTRATA_UNLOAD_WAIT_S)}, json={}, timeout=POLYSTRATA_UNLOAD_WAIT_S + 15
            )
        except requests.ConnectionError:
            return
        except requests.RequestException as error:
            raise RuntimeError(f"could not unload PolyStrata before loading llama.cpp: {error}") from None
        if not response.ok:
            raise RuntimeError(f"PolyStrata did not unload before loading llama.cpp: HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError:
            payload = None
        status = payload.get("status") if isinstance(payload, dict) else None
        if status == "busy":
            raise RuntimeError("PolyStrata is still busy; retry the llama.cpp request once it is idle")
        if status == "unloaded":
            print(f"[{TAG}] PolyStrata unloaded before loading '{self._current.name}'")

    def _start(self) -> None:
        """Caller holds the lock."""
        self._unload_polystrata()
        print(f"[{TAG}] loading profile '{self._current.name}' in a visible terminal on port {self.port}")
        self._proc = llamacpp.launch(conf=self._current, mode=base_cfg.ConsoleTerminalLaunchMode.SPLIT_INDEPENDENT)


class Handler(LazyHandler):
    tag = TAG
    default_unload_wait_s: ClassVar[float] = POLYSTRATA_UNLOAD_WAIT_S

    def _serve_request(self, method: str, body: bytes) -> None:
        try:
            self.backend.acquire(_request_model(body))
        except UnknownModelError as error:
            self._send_error(404, str(error), "model_not_found", error_type="invalid_request_error", param="model")
            return
        except RuntimeError as error:
            self._send_error(503, str(error), "model_conflict", error_type="invalid_request_error")
            return
        self._relay(method, body)


def _parser() -> argparse.ArgumentParser:
    service = base_cfg.LLAMACPP_SERVICE
    parser = argparse.ArgumentParser(
        description="Lazy llama.cpp proxy: starts llama-server on the first request that needs it."
    )
    parser.add_argument("--port", type=int, default=service.port)
    parser.add_argument("--idle-timeout-s", type=int, default=service.idle_timeout_s)
    llamacpp.add_config_args(parser)
    return parser


def backend_for_service(public_port: int | None = None, internal_port: int | None = None) -> Backend:
    """Build the proxy backend from the configured coding profiles for Workbench hosting."""
    service = base_cfg.LLAMACPP_SERVICE
    args = _parser().parse_args([])
    if public_port is not None:
        args.port = public_port
    conf = llamacpp.config_from_args(args, port=service.internal_port if internal_port is None else internal_port)
    configs = _coding_configs(args, conf, conf.port)
    return Backend(configs, args.idle_timeout_s)


def main() -> None:
    service = base_cfg.LLAMACPP_SERVICE
    args = _parser().parse_args()
    backend = backend_for_service(args.port, service.internal_port)
    print(f"[{TAG}] profiles serve models: {', '.join(backend.model_ids)}")
    print(f"[{TAG}] lazy start with visible model terminal; idle unload {args.idle_timeout_s}s")
    serve_lazy_proxy(Handler, backend, service.listen_ip, args.port, backend.port, TAG)


if __name__ == "__main__":
    main()
