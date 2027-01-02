"""AudioCpp build paths, provenance and readiness shared by benchmarks and probes."""

import hashlib
import json
import subprocess
from typing import Any

from src.config import project_config as project_cfg
from src.shared.wait import http_ready, wait_ready

BUILDS = {
    "vulkan": project_cfg.AUDIOCPP_VULKAN_BIN_DIR / project_cfg.exe_name("audiocpp_server"),
    "rocm-release": project_cfg.AUDIOCPP_ROCM_BIN_DIR / project_cfg.exe_name("audiocpp_server"),
}
SERVER_BACKENDS = {"vulkan": "vulkan", "rocm-release": "hip"}


def provenance(name: str) -> dict[str, Any]:
    exe = BUILDS[name]
    directory = exe.parent
    marker = directory / ".release_published_at"
    asset = directory / ".release_asset"
    build = directory / "BUILD.json"
    return {
        "exe": str(exe),
        "exe_sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
        "release_published_at": marker.read_text().strip() if marker.is_file() else None,
        "asset": asset.read_text().strip() if asset.is_file() else None,
        "build": json.loads(build.read_text(encoding="utf-8")) if build.is_file() else None,
    }


def health(port: int) -> bool:
    return http_ready(f"http://127.0.0.1:{port}/health")


def wait_for_health(port: int, process: subprocess.Popen[bytes], timeout_s: float = 90) -> None:
    wait_ready(lambda: health(port), timeout_s, label=f"AudioCpp on port {port}", process=process, interval=0.5)
