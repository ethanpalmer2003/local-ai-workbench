"""Optional public Hub metadata and allow-listed native inspection commands."""

import json
import subprocess
from pathlib import Path
from typing import Any, NotRequired, TypedDict
from urllib.parse import quote

import huggingface_hub
import requests

from scripts.config import project_config as project_cfg
from scripts.config.shared import memory_units
from scripts.download.models.hub_sources import HubFile, parse_url
from scripts.shared.execution_context import ExecutionContext, require_native_execution

LIMIT = 8 * 1024 * 1024


class NativeMetadata(TypedDict):
    """What a native inspector reported, or why no verified inspector could run."""

    status: str
    reason: NotRequired[str]
    command: NotRequired[list[str]]
    returncode: NotRequired[int]
    metadata: NotRequired[object]
    stdout: NotRequired[str]
    stderr: NotRequired[str]
    truncated: NotRequired[bool]
    execution_context: NotRequired[ExecutionContext]


def hub_source(url: str | None) -> HubFile | None:
    try:
        return parse_url(url) if url else None
    except ValueError:
        return None


def hub_metadata(source: HubFile) -> dict[str, Any]:

    info = huggingface_hub.HfApi(token=False).model_info(source.repo_id, revision=source.revision)
    result: dict[str, Any] = {
        "repo": source.repo_id,
        "requested_revision": source.revision,
        "resolved_revision": info.sha,
        "card": info.card_data.to_dict() if info.card_data else {},
        "pipeline_tag": info.pipeline_tag,
        "tags": info.tags,
        "configs": {},
        "errors": [],
    }
    files = {item.rfilename for item in info.siblings or []}
    parent = source.filename.rsplit("/", 1)[0] + "/" if "/" in source.filename else ""
    for name in ("config.json", "generation_config.json", "tokenizer_config.json", "processor_config.json"):
        relative = parent + name if parent + name in files else name
        if relative not in files:
            continue
        url = f"https://huggingface.co/{source.repo_id}/resolve/{quote(info.sha or source.revision, safe='')}/{quote(relative)}"
        try:
            response = requests.get(url, timeout=15)
            response.raise_for_status()
            data = response.content[: LIMIT + 1]
            if len(data) > LIMIT:
                raise ValueError(f"Config exceeds {memory_units.human_size(8 * 1024**2)} metadata limit")
            result["configs"][relative] = json.loads(data)
        except (OSError, ValueError) as error:
            result["errors"].append({"file": relative, "error": str(error)})
    return result


def native_metadata(path: Path, groups: list[str]) -> NativeMetadata:
    if "silero" in path.name.lower():
        return {
            "status": "not_available",
            "reason": "No verified inspector for this auxiliary or Kobold-specific format",
        }
    command = None
    if any(group in ("audiocpp", "speech/both/audiocpp") for group in groups) and path.suffix == ".gguf":
        command = [
            str(project_cfg.AUDIOCPP_SERVER_EXE.with_name(project_cfg.exe_name("audiocpp_cli"))),
            "--model",
            str(path),
            "--inspect",
        ]
    for group, relative, args in (
        ("speech/asr/speechcpp", "vulkan/" + project_cfg.exe_name("speech"), ["info", str(path), "--json"]),
        (
            "speech/asr/nemo-speechcpp",
            "vulkan/bin/" + project_cfg.exe_name("nemo-speech"),
            ["model", "info", str(path)],
        ),
        ("speech/asr/parakeetcpp", "cpu/" + project_cfg.exe_name("parakeet-cli"), ["info", str(path)]),
    ):
        if group in groups and path.suffix == ".gguf":
            command = [str(project_cfg.component(group).framework_dir / relative), *args]
    if command is None:
        return {"status": "not_available", "reason": "No verified metadata-only native inspector for this file/runtime"}
    context = require_native_execution("Model metadata inspector")
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
    output = result.stdout[:524288]
    parsed = {}
    try:
        parsed = json.loads(output)
    except ValueError:
        parsed = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
    return {
        "status": "ok" if result.returncode == 0 else "error",
        "command": command,
        "returncode": result.returncode,
        "metadata": parsed,
        "stdout": output,
        "stderr": result.stderr[:32768],
        "truncated": len(result.stdout) > len(output),
        "execution_context": context,
    }
