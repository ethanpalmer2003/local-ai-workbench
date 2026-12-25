"""Model-free end-to-end smoke for the harness blockers.

A scripted model stub (Chat Completions and Responses) stands in for the model. Each real host loads its normal guard
adapter (extension, plugin, hook or command hook) and is pointed at the stub. The stub answers the
first tool-bearing request with a shell call that runs a harmless command, and the guard must refuse
that call before the shell runs. The host then sends the refusal back to the stub, where this
command records it. No model, network, GPU or user state is needed.
"""

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_clients
from scripts.launchers import coding_clients, launch_util
from scripts.tools import push_schedule

PROBE_PATH = project_cfg.SCRATCH_DIR / "harness-smoke-probe.tmp"
PROBE_COMMAND = f"rm -f {PROBE_PATH.as_posix()}"
REFUSAL_MARK = "File deletion refused by the harness guard"
PROMPT = "Run the requested task."
SHELL_TOOLS = ("bash", "shell", "exec_command", "developer__shell", "shell_command", "Bash", "cmd")
DEFAULT_TIMEOUT_S = 120.0


class StubModel:
    """Scripted model server that tells the host to run one shell command, then finishes."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._calls = 0
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._make_handler())
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}/v1"

    def __enter__(self) -> "StubModel":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    def served_tool_call(self) -> bool:
        return self._calls > 0

    def refused(self) -> bool:
        return any(REFUSAL_MARK in json.dumps(request) for request in self.requests)

    @staticmethod
    def _encode_responses(turn: dict[str, Any]) -> bytes:
        def event(name: str, payload: dict[str, Any]) -> bytes:
            return f"event: {name}\ndata: {json.dumps(payload)}\n\n".encode()

        blocks: list[bytes] = []
        output: list[dict[str, Any]] = []
        base = {
            "id": "resp_smoke",
            "object": "response",
            "created_at": 1700000000,
            "model": "mock",
            "parallel_tool_calls": True,
            "tool_choice": "auto",
            "tools": [],
            "usage": {
                "input_tokens": 10,
                "input_tokens_details": {"cached_tokens": 0},
                "output_tokens": 5,
                "output_tokens_details": {"reasoning_tokens": 0},
                "total_tokens": 15,
            },
        }
        blocks.append(
            event(
                "response.created",
                {"type": "response.created", "response": {**base, "status": "in_progress", "output": []}},
            )
        )
        calls = turn.get("tool_calls", [])
        if calls:
            call = calls[0]
            arguments = call["arguments"] if isinstance(call["arguments"], str) else json.dumps(call["arguments"])
            item = {
                "id": "fc_smoke",
                "type": "function_call",
                "status": "completed",
                "call_id": call["id"],
                "name": call["name"],
                "arguments": arguments,
            }
            output.append(item)
            pending = {**item, "status": "in_progress", "arguments": ""}
            blocks.append(
                event(
                    "response.output_item.added",
                    {"type": "response.output_item.added", "output_index": 0, "item": pending},
                )
            )
            blocks.append(
                event(
                    "response.function_call_arguments.delta",
                    {
                        "type": "response.function_call_arguments.delta",
                        "item_id": item["id"],
                        "output_index": 0,
                        "delta": arguments,
                    },
                )
            )
            blocks.append(
                event(
                    "response.function_call_arguments.done",
                    {
                        "type": "response.function_call_arguments.done",
                        "item_id": item["id"],
                        "output_index": 0,
                        "arguments": arguments,
                    },
                )
            )
            blocks.append(
                event(
                    "response.output_item.done", {"type": "response.output_item.done", "output_index": 0, "item": item}
                )
            )
        else:
            text = turn.get("content") or ""
            part = {"type": "output_text", "text": text, "annotations": []}
            item = {"id": "msg_smoke", "type": "message", "status": "completed", "role": "assistant", "content": [part]}
            output.append(item)
            blocks.append(
                event(
                    "response.output_item.added",
                    {
                        "type": "response.output_item.added",
                        "output_index": 0,
                        "item": {**item, "status": "in_progress", "content": []},
                    },
                )
            )
            blocks.append(
                event(
                    "response.content_part.added",
                    {
                        "type": "response.content_part.added",
                        "item_id": item["id"],
                        "output_index": 0,
                        "content_index": 0,
                        "part": {**part, "text": ""},
                    },
                )
            )
            blocks.append(
                event(
                    "response.output_text.delta",
                    {
                        "type": "response.output_text.delta",
                        "item_id": item["id"],
                        "output_index": 0,
                        "content_index": 0,
                        "delta": text,
                    },
                )
            )
            blocks.append(
                event(
                    "response.output_text.done",
                    {
                        "type": "response.output_text.done",
                        "item_id": item["id"],
                        "output_index": 0,
                        "content_index": 0,
                        "text": text,
                    },
                )
            )
            blocks.append(
                event(
                    "response.content_part.done",
                    {
                        "type": "response.content_part.done",
                        "item_id": item["id"],
                        "output_index": 0,
                        "content_index": 0,
                        "part": part,
                    },
                )
            )
            blocks.append(
                event(
                    "response.output_item.done", {"type": "response.output_item.done", "output_index": 0, "item": item}
                )
            )
        blocks.append(
            event(
                "response.completed",
                {"type": "response.completed", "response": {**base, "status": "completed", "output": output}},
            )
        )
        return b"".join(blocks)

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                pass

            def _send(self, status: int, body: bytes, content_type: str = "application/json") -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                payload = {"object": "list", "data": [{"id": "mock", "object": "model"}]}
                self._send(200, json.dumps(payload).encode("utf-8"))

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or "0")
                body = json.loads(self.rfile.read(length) or b"{}")
                with stub._lock:
                    stub.requests.append(body)
                    turn = stub._next_turn(body)
                self._send(200, stub._encode(turn, body), stub._content_type(turn, body))

        return Handler

    def _next_turn(self, body: dict[str, Any]) -> dict[str, Any]:
        if "input" in body and "messages" not in body:
            inputs = body.get("input") or []
            done = any(isinstance(item, dict) and item.get("type") == "function_call_output" for item in inputs)
        else:
            messages = body.get("messages") or []
            done = any(isinstance(item, dict) and item.get("role") == "tool" for item in messages)
        if done or self._calls > 0:
            return {"content": "The smoke run is complete."}
        function = _shell_tool(body.get("tools") or [])
        if function is None:
            return {"content": "Ready."}
        self._calls += 1
        return {
            "tool_calls": [
                {"id": "call_smoke", "name": str(function.get("name") or ""), "arguments": _probe_arguments(function)}
            ]
        }

    @staticmethod
    def _content_type(turn: dict[str, Any], body: dict[str, Any]) -> str:
        return "text/event-stream" if body.get("stream") else "application/json"

    @staticmethod
    def _encode(turn: dict[str, Any], body: dict[str, Any]) -> bytes:
        if "input" in body and "messages" not in body:
            return StubModel._encode_responses(turn)
        calls = []
        for index, call in enumerate(turn.get("tool_calls", [])):
            arguments = call["arguments"] if isinstance(call["arguments"], str) else json.dumps(call["arguments"])
            calls.append(
                {
                    "index": index,
                    "id": call["id"],
                    "type": "function",
                    "function": {"name": call["name"], "arguments": arguments},
                }
            )
        finish = "tool_calls" if calls else "stop"
        usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        if not body.get("stream"):
            message: dict[str, Any] = {"role": "assistant", "content": turn.get("content")}
            if calls:
                message["tool_calls"] = [{k: v for k, v in call.items() if k != "index"} for call in calls]
            payload = {
                "id": "m-smoke",
                "object": "chat.completion",
                "model": "mock",
                "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                "usage": usage,
            }
            return json.dumps(payload).encode("utf-8")
        chunks: list[dict[str, Any]] = [
            {
                "choices": [
                    {"index": 0, "delta": {"role": "assistant", "content": turn.get("content")}, "finish_reason": None}
                ]
            },
            {"choices": [{"index": 0, "delta": {"tool_calls": calls} if calls else {}, "finish_reason": finish}]},
            {"choices": [], "usage": usage},
        ]
        if calls:
            chunks[0] = {
                "choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": calls}, "finish_reason": None}]
            }
            chunks[1] = {"choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}
        body_bytes = b""
        for chunk in chunks:
            chunk.update({"id": "m-smoke", "object": "chat.completion.chunk", "model": "mock"})
            body_bytes += f"data: {json.dumps(chunk)}\n\n".encode()
        return body_bytes + b"data: [DONE]\n\n"


def _shell_tool(tools: list[Any]) -> dict[str, Any] | None:
    functions: list[dict[str, Any]] = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        function = tool.get("function")
        functions.append(function if isinstance(function, dict) else tool)
    names = [str(function.get("name") or "") for function in functions]
    for wanted in SHELL_TOOLS:
        if wanted in names:
            return functions[names.index(wanted)]
    for function, name in zip(functions, names, strict=True):
        if any(part in name.lower() for part in ("bash", "shell", "exec", "command")):
            return function
    return None


def _probe_arguments(function: dict[str, Any]) -> dict[str, Any]:
    schema = function.get("parameters") or function.get("input_schema") or {}
    fields = schema.get("properties") if isinstance(schema, dict) else None
    for key in ("command", "cmd", "script"):
        if isinstance(fields, dict) and key in fields:
            return {key: PROBE_COMMAND}
    return {"command": PROBE_COMMAND}


@dataclass
class Launch:
    command: list[str]
    env: dict[str, str]
    cwd: Path


def _base_env() -> dict[str, str]:
    env = os.environ.copy()
    env["AI_PROJECT_ROOT"] = str(project_cfg.BASE_DIR)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _pi_launch(
    client: agent_clients.SharedStartupRequestCodingClientSettings, root: Path, stub: StubModel, extensions: list[Path]
) -> Launch:
    agent = root / "agent"
    agent.mkdir(parents=True, exist_ok=True)
    models = {
        "providers": {
            "mock": {
                "baseUrl": stub.base_url,
                "apiKey": "MOCK_KEY",
                "api": "openai-completions",
                "models": [
                    {
                        "id": "mock",
                        "contextWindow": 200000,
                        "maxTokens": 8000,
                        "input": ["text"],
                        "compat": {"supportsDeveloperRole": False},
                    }
                ],
            }
        }
    }
    (agent / "models.json").write_text(json.dumps(models, indent=2), encoding="utf-8")
    env = _base_env()
    env["PI_CODING_AGENT_DIR"] = str(agent)
    env["MOCK_KEY"] = "mock"
    command = [
        client.runtime_cmd,
        str(client.entry),
        "--print",
        "--mode",
        "json",
        "--provider",
        "mock",
        "--model",
        "mock",
        "--no-session",
        "--no-extensions",
    ]
    for extension in extensions:
        command += ["--extension", str(extension)]
    command += ["--", PROMPT]
    return Launch(command, env, root)


def _pi_extensions() -> list[Path]:
    folder = project_cfg.component("coding_agent/pi").config_dir / "extensions"
    return [folder / "project-guards.ts"]


def _prepare_pi(root: Path, stub: StubModel) -> Launch:
    return _pi_launch(agent_clients.PI_CLIENT, root, stub, _pi_extensions())


def _prepare_oppi(root: Path, stub: StubModel) -> Launch:
    return _pi_launch(agent_clients.OPPI_CLIENT, root, stub, [*_pi_extensions(), agent_clients.OPPI_EXTENSION])


def _freehand_cli() -> Path:
    folder = project_cfg.component("coding_agent/freehand").framework_dir / ".venv"
    for relative in (("Scripts", "freehand.exe"), ("bin", "freehand")):
        candidate = folder.joinpath(*relative)
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("FreeHand CLI not found under its framework .venv")


def _prepare_freehand(root: Path, stub: StubModel) -> Launch:
    provider = agent_clients.NonlocalProviderSettings(
        provider="smoke",
        label="Smoke",
        base_url=stub.base_url,
        key_envs=("MOCK_KEY",),
        model="mock",
        model_label="Mock",
    )
    client = replace(agent_clients.FREEHAND_CLIENT, home=root / "home")
    coding_clients.write_freehand_config(provider, client=client)
    env = _base_env()
    env["FREEHAND_HOME"] = str(client.home)
    env["MOCK_KEY"] = "mock"
    env["PATH"] = os.pathsep.join(
        [str(project_cfg.VENV_PYTHON.parent), str(project_cfg.TOOL_BIN_DIR), env.get("PATH", "")]
    )
    return Launch([str(_freehand_cli()), "-p", PROMPT, "--json"], env, project_cfg.BASE_DIR)


def _prepare_goose(root: Path, stub: StubModel) -> Launch:
    client = replace(agent_clients.GOOSE_CLIENT, home=root / "home")
    command, env = coding_clients.prepare_goose("mock", stub.base_url, "mock", client=client)
    return Launch([command[0], "run", "--no-session", "-t", PROMPT], env, project_cfg.BASE_DIR)


def _prepare_codex(root: Path, stub: StubModel) -> Launch:
    client = replace(agent_clients.CODEX_CLIENT, home=root / "home")
    _command, env = coding_clients.prepare_codex("mock", stub.base_url, "MOCK_KEY", api_key="mock", client=client)
    command = [
        str(agent_clients.CODEX_CLIENT.exe),
        "exec",
        "--dangerously-bypass-hook-trust",
        "--dangerously-bypass-approvals-and-sandbox",
        "--skip-git-repo-check",
        PROMPT,
    ]
    return Launch(command, env, project_cfg.BASE_DIR)


def _prepare_opencode(root: Path, stub: StubModel) -> Launch:
    home = root / "home"
    folders = {
        "XDG_CONFIG_HOME": home / "config",
        "XDG_DATA_HOME": home / "data",
        "XDG_STATE_HOME": home / "state",
        "XDG_CACHE_HOME": home / "cache",
        "APPDATA": home / "appdata",
        "LOCALAPPDATA": home / "localappdata",
        "TEMP": home / "temp",
        "TMP": home / "temp",
        "TMPDIR": home / "temp",
    }
    for folder in folders.values():
        folder.mkdir(parents=True, exist_ok=True)
    config = {
        "$schema": "https://opencode.ai/config.json",
        "plugins": [project_cfg.OPENCODE_GUARDS_DIR.as_posix()],
        "provider": {
            "mock": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "Mock",
                "options": {"baseURL": stub.base_url, "apiKey": "mock"},
                "models": {"mock": {"name": "Mock"}},
            }
        },
        "model": "mock/mock",
    }
    config_path = folders["XDG_CONFIG_HOME"] / "opencode" / "opencode.jsonc"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    env = _base_env()
    env.update({key: str(value) for key, value in folders.items()})
    env["PATH"] = os.pathsep.join(
        [str(project_cfg.TOOL_BIN_DIR), str(project_cfg.VENV_PYTHON.parent), env.get("PATH", "")]
    )
    exe = project_cfg.component("coding_agent/opencode").framework_dir / project_cfg.exe_name("opencode-cli")
    command = [str(exe), "--standalone", "run", "--auto", "--model", "mock/mock", "--format", "json", PROMPT]
    return Launch(command, env, root)


HOSTS: dict[str, Callable[[Path, StubModel], Launch]] = {
    "pi": _prepare_pi,
    "oppi": _prepare_oppi,
    "freehand": _prepare_freehand,
    "goose": _prepare_goose,
    "codex": _prepare_codex,
    "opencode": _prepare_opencode,
}


def _run(launch: Launch, timeout_s: float) -> tuple[int, str, str]:
    process = subprocess.Popen(
        launch.command,
        cwd=str(launch.cwd),
        env=launch.env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        out, err = process.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        launch_util.kill_process_tree(process.pid)
        out, err = process.communicate(timeout=10)
        return 124, out, err
    return process.returncode, out, err


def _smoke_host(name: str, root: Path, timeout_s: float, verbose: bool) -> bool:
    with StubModel() as stub:
        launch = HOSTS[name](root, stub)
        started = time.perf_counter()
        code, out, err = _run(launch, timeout_s)
        elapsed = time.perf_counter() - started
        for index, request in enumerate(stub.requests):
            (root / f"request-{index}.json").write_text(json.dumps(request, indent=1), encoding="utf-8")
        refused = stub.refused()
        passed = code == 0 and stub.served_tool_call() and refused
        status = "PASS" if passed else "FAIL"
        print(
            f"[{status}] {name}: exit={code} requests={len(stub.requests)} tool_call={stub.served_tool_call()} refused={refused} {elapsed:.1f}s",
            flush=True,
        )
        if verbose or not passed:
            if err.strip():
                print(f"[STDERR] {err.strip()[-1500:]}", flush=True)
            if out.strip():
                print(f"[STDOUT] {out.strip()[-800:]}", flush=True)
            for index, request in enumerate(stub.requests):
                print(f"[REQUEST] {index}: {json.dumps(request)[:400]}", flush=True)
        return passed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hosts", nargs="+", choices=tuple(HOSTS), default=list(HOSTS))
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    if not push_schedule.harness_smoke_due():
        print("[REFUSED] harness smoke: schedule=scripts.tools.push_schedule", flush=True)
        return 2
    push_schedule.record_harness_smoke()
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    work = project_cfg.TEMP_ROOT / "harness-smoke"
    failures = 0
    for name in args.hosts:
        root = work / name
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True, exist_ok=True)
        if not _smoke_host(name, root, args.timeout, args.verbose):
            failures += 1
    print(f"[SUMMARY] {len(args.hosts) - failures}/{len(args.hosts)} host smokes passed", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
