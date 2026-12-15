"""Kobold reply, text splitting and AudioCpp speech requests shared by benchmarks and probes."""

import base64
import json
import shutil
import subprocess
import time
from collections.abc import Iterator
from typing import Any

import requests

from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg

NODE_SEGMENTER = """
const fs = require('node:fs');
const vm = require('node:vm');
let text = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', chunk => text += chunk);
process.stdin.on('end', () => {
  const mode = process.argv[1];
  const controls = Object.fromEntries(['enabled','buffer','rate','transport','text-mode','text-limit','tone-tags','tone-help',
    'policy','frames','lookahead','stop','close','status'].map(id => ['#kas-' + id, {
      id:'kas-' + id, value:'', checked:true, type:id === 'enabled' ? 'checkbox' : 'number'}]));
  const node = () => ({append() {}, setAttribute() {}, addEventListener() {},
    querySelector(id) { return controls[id]; }, querySelectorAll() { return Object.values(controls); }});
  const scope = vm.createContext({console, Intl, URL,
    document:{createElement:node, body:node(), querySelector:node},
    window:{koboldAudioSettings:{streaming_enabled:true, playback_buffer_ms:2000,
      pcm_sample_rate:24000, text_mode:mode, text_limit:400}},
    localStorage:{getItem() { return null; }}, closeTopNav() {}});
  vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), scope);
  process.stdout.write(JSON.stringify(scope.window.koboldAudioStream.chunkText(text)));
});
"""


def _events(url: str, payload: dict[str, Any], timeout: float) -> Iterator[dict[str, Any]]:
    """Yield server-sent events until the stream ends, raising on an error event."""
    with requests.post(url, json=payload, timeout=timeout, stream=True) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                return
            event = json.loads(data)
            if event.get("error") or event.get("type") == "error":
                raise RuntimeError(f"stream failed: {event}")
            yield event


def kobold_reply(timeout: float, max_tokens: int) -> dict[str, Any]:
    url = f"http://127.0.0.1:{speech_cfg.KOBOLDCPP_KCPPS_ARGS['port']}/v1/chat/completions"
    payload = {
        "model": speech_cfg.KOBOLDCPP_SERVICE.model,
        "messages": [
            {
                "role": "system",
                "content": "Write natural spoken replies in about five sentences. Use brief narration and dialogue; "
                "no list or heading.",
            },
            {"role": "user", "content": "Describe a quiet scouting mission near an enemy facility with a teammate."},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.7,
        "seed": 4321,
        "stream": True,
    }
    started = time.perf_counter()
    first_token = None
    finish_reason = None
    tokens: list[str] = []
    for event in _events(url, payload, timeout):
        choices = event.get("choices") or [{}]
        finish_reason = choices[0].get("finish_reason") or finish_reason
        delta = choices[0].get("delta", {})
        if token := delta.get("content"):
            if first_token is None:
                first_token = time.perf_counter() - started
            tokens.append(str(token))
    text = "".join(tokens).strip()
    if not text:
        raise RuntimeError("chat model returned no generated text")
    return {
        "text": text,
        "elapsed_seconds": time.perf_counter() - started,
        "first_token_seconds": first_token,
        "stream_content_events": len(tokens),
        "finish_reason": finish_reason,
    }


def split_text(text: str, mode: str) -> list[str]:
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node.js is required to match Kobold Lite's Intl.Segmenter sentence mode")
    result = subprocess.run(
        [
            node,
            "-e",
            NODE_SEGMENTER,
            mode,
            str(project_cfg.component("koboldcpp").launcher_dir / "kobold_streaming.js"),
        ],
        input=text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=10,
    )
    chunks = json.loads(result.stdout)
    if not chunks:
        raise RuntimeError(f"Kobold mode {mode!r} produced no speech chunks")
    return chunks


def speech_request(text: str, timeout: float) -> dict[str, Any]:
    url = f"http://127.0.0.1:{speech_cfg.AUDIOCPP_SERVICE.port}/v1/audio/speech"
    payload = {
        "input": text,
        "model": speech_cfg.AUDIOCPP_SERVICE.model,
        "voice": speech_cfg.AUDIOCPP_SERVICE.voice,
        "stream": True,
        "response_format": "pcm",
        "stream_format": "sse",
        "options": {"seed": "4321"},
    }
    started = time.perf_counter()
    first_data = None
    pcm = bytearray()
    audio_chunks: list[dict[str, float]] = []
    complete = False
    for event in _events(url, payload, timeout):
        if event.get("type") == "speech.audio.delta":
            chunk = base64.b64decode(event["audio"])
            arrival = time.perf_counter() - started
            first_data = arrival if first_data is None else first_data
            duration = len(chunk) / 48000
            audio_chunks.append({"arrival": arrival, "duration": duration})
            pcm.extend(chunk)
            complete = True
    if not complete or not pcm:
        raise RuntimeError("AudioCpp returned incomplete or empty PCM")
    return {
        "pcm": bytes(pcm),
        "elapsed_seconds": time.perf_counter() - started,
        "first_data_seconds": first_data,
        "audio_seconds": len(pcm) / 48000,
        "chunks": audio_chunks,
    }
