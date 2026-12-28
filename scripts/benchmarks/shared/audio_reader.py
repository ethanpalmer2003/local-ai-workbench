"""One reader for streamed speech responses, in raw PCM or server-sent audio events."""

import base64
import json
from dataclasses import dataclass, field
from typing import Any

from scripts.shared.io.json_values import object_value


def stream_event(data: bytes) -> dict[str, Any]:
    """One decoded stream event, raising when the server reports an error."""
    event = object_value(json.loads(data), "stream event")
    if event.get("error") or event.get("type") == "error":
        raise RuntimeError(f"stream failed: {event}")
    return event


@dataclass
class AudioReader:
    transport: str
    rate: int
    pending: bytes = b""
    pcm: bytearray = field(default_factory=bytearray)
    complete: bool = False

    def feed(self, chunk: bytes) -> int:
        before = len(self.pcm) // 2 * 2
        if self.transport == "audio":
            self.pcm.extend(chunk)
            return len(self.pcm) // 2 * 2 - before
        self.pending += chunk
        while b"\n" in self.pending:
            line, self.pending = self.pending.split(b"\n", 1)
            self.event(line)
        return len(self.pcm) // 2 * 2 - before

    def event(self, line: bytes) -> None:
        if not line.startswith(b"data:"):
            return
        data = line[5:].strip()
        if data == b"[DONE]":
            self.complete = True
            return
        event = stream_event(data)
        if event.get("type") == "speech.audio.delta":
            self.pcm.extend(base64.b64decode(event["audio"], validate=True))

    def finish(self) -> None:
        if self.transport == "sse" and self.pending.strip():
            self.event(self.pending)
        if self.transport == "sse" and not self.complete:
            raise RuntimeError("SSE stream missing completion marker")
        if not self.pcm or len(self.pcm) % 2:
            raise RuntimeError("Empty audio or incomplete PCM sample")
        if self.pcm[:4] == b"RIFF":
            raise RuntimeError("Expected headerless PCM; server returned WAV")
