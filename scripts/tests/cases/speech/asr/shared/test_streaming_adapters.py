"""Native and WebSocket ownership/framing contracts. No native libraries loaded."""

import ctypes
import io
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from scripts.launchers.shared.transport.http_input import chunks
from scripts.launchers.speech.asr.parakeetcpp.streaming import Model, clean_transcript
from scripts.launchers.speech.asr.shared.streaming.websocket_stream import WebSocketBridge


class StreamingAdapters(unittest.TestCase):
    def test_parakeet_locale_marker_is_removed_only_at_the_end(self):
        self.assertEqual(clean_transcript("Bonjour. <fr-FR>"), "Bonjour.")
        self.assertEqual(clean_transcript("Say <en-US> inside a sentence."), "Say <en-US> inside a sentence.")

    def test_nemo_events_normalize_and_stream_ownership_is_bounded(self):
        frames: list[dict[str, Any]] = []
        bridge = WebSocketBridge(
            "ws://127.0.0.1:9999/v1/audio/transcriptions/realtime", "fr", Path("unused.log"), sender=frames.append
        )
        stream = bridge.stream()
        stream.receive({"event": {"type": "session.updated"}})
        stream.start()
        self.assertEqual(frames[-1]["session"]["endpointing_ms"], 10000)
        stream.send(b"ab")
        stream.finish()
        self.assertEqual(frames[-1]["op"], "commit")
        stream.receive({"event": {"type": "conversation.item.input_audio_transcription.delta", "delta": "Bon"}})
        stream.receive(
            {"event": {"type": "conversation.item.input_audio_transcription.completed", "transcript": "Bonjour"}}
        )
        self.assertEqual(stream.events.get_nowait()["delta"], "Bon")
        self.assertEqual(stream.events.get_nowait()["text"], "Bonjour")
        self.assertTrue(stream.done.is_set())
        other = bridge.stream()
        with self.assertRaisesRegex(RuntimeError, "capacity"):
            bridge.stream()
        stream.close()
        other.close()
        self.assertEqual(bridge.streams, {})

    def test_parakeet_strings_and_sessions_are_freed_once(self):
        text = ctypes.create_string_buffer(b"hello")
        pointer = ctypes.addressof(text)
        calls: dict[str, list[tuple[object, ...]]] = {
            key: [] for key in ("free", "free_stream", "free_string", "load", "last_error", "begin", "feed", "finalize")
        }

        def record(name: str, result: object = None):
            def call(*args: object) -> object:
                calls[name].append(args)
                return result

            return call

        functions = {
            "free": record("free"),
            "free_stream": record("free_stream"),
            "free_string": record("free_string"),
            "load": record("load", 1),
            "last_error": record("last_error", b"failure"),
            "stream_begin_lang": record("begin", 2),
            "stream_feed": record("feed", pointer),
            "stream_finalize": record("finalize", pointer),
        }
        functions["stream_free"] = functions["free_stream"]
        library = SimpleNamespace(bind=lambda name, _args, _result: functions[name], close=lambda: None)
        with (
            patch("scripts.launchers.speech.asr.parakeetcpp.streaming.require_native_execution"),
            patch("scripts.launchers.speech.asr.parakeetcpp.streaming.NativeLibrary", return_value=library),
        ):
            model = Model(Path("unused.dll"), Path("unused.gguf"))
            stream = model.stream("fr")
            self.assertEqual(stream.push(bytes(1024)), "hello")
            self.assertEqual(stream.finish(), "hello")
            stream.close()
            stream.close()
            model.close()
            model.close()
        self.assertEqual(len(calls["free_string"]), 2)
        self.assertEqual(calls["free_stream"], [(2,)])
        self.assertEqual(calls["free"], [(1,)])

    def test_chunked_pcm_is_bounded_and_rejects_incomplete_samples(self):
        def handler(data):
            return SimpleNamespace(headers={"Transfer-Encoding": "chunked"}, rfile=io.BytesIO(data))

        response = handler(b"2\r\nab\r\n0\r\n\r\n")
        self.assertEqual(list(chunks(response)), [b"ab"])
        for data in (b"1\r\na\r\n", b"2\r\na", b"-1\r\n", b"200000\r\n"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                list(chunks(handler(data)))


if __name__ == "__main__":
    unittest.main()
