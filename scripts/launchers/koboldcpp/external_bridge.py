"""Serve Lite's Kobold-protocol generation from the external llama.cpp server.

The embedded Lite keeps posting to its own origin even when an OpenAI provider is configured, so the
proxy answers those two paths itself instead of forwarding a payload the no-model Kobold cannot serve.
Kobold field -> OpenAI completion field. Unknown keys stay out of the upstream request
"""

import json
from collections.abc import Iterator
from typing import Any

import requests

from scripts.launchers.proxy_util import ResponseWriter, send_bytes

STREAM_PATH = "/api/extra/generate/stream"
GENERATE_PATHS = (STREAM_PATH, "/api/v1/generate")

PASSTHROUGH = {
    "temperature": "temperature",
    "top_p": "top_p",
    "top_k": "top_k",
    "rep_pen": "repetition_penalty",
    "presence_penalty": "presence_penalty",
    "frequency_penalty": "frequency_penalty",
}


def _chat_request(payload: dict[str, Any], stream: bool) -> dict[str, Any]:
    """Kobold prompt to one OpenAI chat request, so the model's own template applies.

    Lite posts a single Kobold-protocol `prompt`. Sending it to `/completions` skips the chat template,
    and a templated model answers that raw text with free-running garbage. The memory text becomes the
    system message and the prompt the user turn.
    """
    messages: list[dict[str, str]] = []
    memory = str(payload.get("memory") or "").strip()
    if memory:
        messages.append({"role": "system", "content": memory})
    messages.append({"role": "user", "content": str(payload.get("prompt") or "").strip()})
    request: dict[str, Any] = {
        "messages": messages,
        "max_tokens": int(payload.get("max_length") or 128),
        "stream": stream,
    }
    for source, target in PASSTHROUGH.items():
        value = payload.get(source)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            request[target] = value
    stops = [
        str(item.get("sequence", "") if isinstance(item, dict) else item) for item in payload.get("stop_sequence") or []
    ]
    if stops := [stop for stop in stops if stop]:
        request["stop"] = stops
    return request


def _frame(token: str) -> bytes:
    """One Lite SSE message frame."""
    return f"event: message\ndata: {json.dumps({'token': token})}\n\n".encode()


def _streamed_token(line: bytes) -> str:
    """Text carried by one llama.cpp server-sent event, or an empty string.

    a chat stream carries deltas. A
    completion stream carries text
    """
    line = line.strip()
    if not line.startswith(b"data:"):
        return ""
    data = line[5:].strip()
    if not data or data == b"[DONE]":
        return ""
    try:
        payload = json.loads(data)
    except json.JSONDecodeError:
        return ""
    if not isinstance(payload, dict):
        return ""
    choices = payload.get("choices") or []
    if not choices:
        return ""
    delta = choices[0].get("delta") or {}
    return str(delta.get("content") or choices[0].get("text") or "")


def _completion_text(body: bytes) -> str:
    payload = json.loads(body or b"{}")
    if not isinstance(payload, dict):
        return ""
    choices = payload.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    return str(message.get("content") or choices[0].get("text") or "")


def _call(base: str, request: dict[str, Any]) -> requests.Response:
    url = base.rstrip("/") + "/chat/completions"
    return requests.post(url, json=request, timeout=300, stream=True)


def _generated_text(base: str, payload: dict[str, Any]) -> str:
    with _call(base, _chat_request(payload, stream=False)) as response:
        response.raise_for_status()
        return _completion_text(response.content)


def _tokens(base: str, payload: dict[str, Any]) -> Iterator[str]:
    with _call(base, _chat_request(payload, stream=True)) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if token := _streamed_token(line):
                yield token


def respond(handler: ResponseWriter, base: str, path: str, body: bytes) -> None:
    """Answer one Lite generation request from the external server, in the shapes Lite parses."""
    payload = json.loads(body or b"{}")
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object")
    if path != STREAM_PATH:
        text = _generated_text(base, payload)
        send_bytes(handler, 200, json.dumps({"results": [{"text": text}]}).encode(), "application/json")
        return
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream")
    handler.send_header("Cache-Control", "no-cache")
    handler.send_header("Connection", "close")
    handler.end_headers()
    handler.close_connection = True
    try:
        for token in _tokens(base, payload):
            handler.wfile.write(_frame(token))
            handler.wfile.flush()
    except (BrokenPipeError, ConnectionResetError):
        return
