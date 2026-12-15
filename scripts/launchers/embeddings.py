"""Embedding server lifecycle: llama.cpp serving the cataloged embedding model.

One server serves the documentation duplicate check, and an existing matching server is reused.
Settings live with the other launcher settings in `launcher_base`.
"""

import subprocess
from typing import Any

from scripts.config.launcher_base import EMBEDDINGS_SERVER
from scripts.launchers.shared.services import native


def url() -> str:
    return native.service_url(EMBEDDINGS_SERVER.port)


def ready() -> bool:
    return native.service_ready(EMBEDDINGS_SERVER.port, strict=True)


def _command() -> list[str]:
    settings = EMBEDDINGS_SERVER
    return [
        str(settings.exe),
        "-m",
        str(settings.model),
        "--embeddings",
        "--pooling",
        settings.pooling,
        "--host",
        "127.0.0.1",
        "--port",
        str(settings.port),
        "-c",
        str(settings.context),
        "-b",
        str(settings.batch),
        "-ub",
        str(settings.batch),
        "--parallel",
        "1",
        "-ngl",
        "99",
        "--no-webui",
    ]


def _matching_server() -> bool:
    return native.matches(_command())


def start() -> subprocess.Popen[Any] | None:
    settings = EMBEDDINGS_SERVER
    return native.start_server(
        _command(),
        (settings.exe, settings.model),
        settings.port,
        "Embedding model",
        ready,
        _matching_server,
        int(settings.startup_timeout_s),
        env=settings.env or None,
        component_key="embeddings",
    )
