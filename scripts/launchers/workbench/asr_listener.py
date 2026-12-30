"""Cheap ASR listener hosted by Workbench. speech routes use the in-process practice dispatcher."""

from typing import ClassVar

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.proxy_util import (
    ProxyHandlerMixin,
    ProxyRoute,
    ThreadedServer,
    build_forward_headers,
    read_request_body,
    relay_stream,
    start_proxy,
)


class _WorkbenchRelay(ProxyHandlerMixin):
    tag = "asr-listener"
    upstream: ClassVar[str] = ""

    def _forward(self, method: str) -> None:
        body = read_request_body(self)
        try:
            relay_stream(
                self, method, self.upstream + self.path, build_forward_headers(self.headers, body), body, self.tag
            )
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True


def start_listener(public_port: int, *, quiet: bool = False) -> ThreadedServer:
    """Bind the ASR gateway port and relay to Workbench, which starts the selected engine lazily."""
    upstream = f"http://127.0.0.1:{base_cfg.WORKBENCH.port}"
    handler = type("AsrListenerHandler", (_WorkbenchRelay,), {"upstream": upstream})
    return start_proxy(
        ProxyRoute(handler, speech_cfg.ASR_SERVICE.host, public_port, upstream, "asr-listener"), quiet=quiet
    )
