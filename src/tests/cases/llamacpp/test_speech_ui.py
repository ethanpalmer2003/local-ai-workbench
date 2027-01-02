"""Native UI routing and injection. No model startup or network access."""

import subprocess
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from src.config.coding_agent import clients as coding_clients
from src.launchers.llamacpp import speech_ui
from src.tests.shared.model_free import fixture_processes
from src.tests.shared.paths import CasePaths


class _Runtime:
    def __init__(self) -> None:
        self.loaded: list[str] = []
        self.ready = threading.Event()

    def load(self, stage: str) -> None:
        self.loaded.append(stage)
        self.ready.set()


def _sender(sent: list[tuple[object, int, bytes, str]]):
    def send(_handler: object, status: int, body: bytes, content_type: str) -> None:
        sent.append((_handler, status, body, content_type))

    return send


class SpeechUiTests(unittest.TestCase):
    def test_native_ui_injects_shared_client_and_loads_only_chat(self):
        handler = SimpleNamespace(path="/ui/llama/", headers={})
        runtime = _Runtime()
        sent: list[tuple[object, int, bytes, str]] = []
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "index.html").write_text("<html><head></head><body>native</body></html>")
            self.assertTrue(speech_ui.route(handler, "GET", runtime, directory=root, sender=_sender(sent)))
        self.assertTrue(runtime.ready.wait(2))
        self.assertEqual(runtime.loaded, ["llm"])
        html = sent[0][2].decode()
        self.assertIn("/shared/browser/speech_client.js", html)
        self.assertIn("/llama-speech.js", html)
        self.assertIn("<body>native", html)

    def test_practice_route_and_non_get_requests_are_untouched(self):
        runtime = _Runtime()
        self.assertFalse(speech_ui.route(SimpleNamespace(path="/practice/language/", headers={}), "GET", runtime))
        self.assertFalse(speech_ui.route(SimpleNamespace(path="/ui/llama/", headers={}), "POST", runtime))
        self.assertEqual(runtime.loaded, [])

    def test_native_pwa_cannot_take_over_shared_origin(self):
        sent: list[tuple[object, int, bytes, str]] = []
        self.assertTrue(
            speech_ui.route(
                SimpleNamespace(path="/sw.js", headers={"Service-Worker": "script"}),
                "GET",
                _Runtime(),
                sender=_sender(sent),
            )
        )
        self.assertEqual(sent[0][1], 404)

    def test_built_assets_are_served_without_loading_models(self):
        runtime = _Runtime()
        sent: list[tuple[object, int, bytes, str]] = []
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "_app").mkdir()
            (root / "_app/controls.js").write_text("window.nativeControls = true;")
            sender = _sender(sent)
            self.assertTrue(
                speech_ui.route(
                    SimpleNamespace(path="/_app/controls.js", headers={}), "GET", runtime, directory=root, sender=sender
                )
            )
            self.assertTrue(
                speech_ui.route(
                    SimpleNamespace(path="/ui/llama/_app/controls.js", headers={}),
                    "GET",
                    runtime,
                    directory=root,
                    sender=sender,
                )
            )
            self.assertFalse(
                speech_ui.route(
                    SimpleNamespace(path="/../index.html", headers={}), "GET", runtime, directory=root, sender=sender
                )
            )
        self.assertIn(b"nativeControls", sent[0][2])
        self.assertEqual(runtime.loaded, [])

    def test_missing_build_fails_before_model_start(self):
        runtime = _Runtime()
        with (
            CasePaths(__file__).temporary_directory() as folder,
            self.assertRaisesRegex(RuntimeError, "Build the native speech UI"),
        ):
            speech_ui.route(SimpleNamespace(path="/ui/llama/", headers={}), "GET", runtime, directory=Path(folder))
        self.assertEqual(runtime.loaded, [])

    @fixture_processes()
    def test_shared_browser_speech_transport(self):
        result = subprocess.run(
            [coding_clients.PI_CLIENT.runtime_cmd, str(Path(__file__).with_name("speech_ui.cjs"))],
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
