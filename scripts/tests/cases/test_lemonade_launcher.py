"""Lemonade Server startup configuration. No process is started and no model is loaded."""

import json
import unittest
from dataclasses import replace
from pathlib import Path

from scripts.config import launcher_speech as speech_cfg
from scripts.launchers import lemonade_server as lemonade
from scripts.tests.shared import process_fixtures
from scripts.tests.shared.paths import CasePaths


class LemonadeOwnedStartTests(unittest.TestCase):
    def test_an_owned_start_joins_the_launch_job_and_a_plain_start_does_not(self):
        process = process_fixtures.fake_process(pid=99)
        binds: list[bool] = []

        def launch(_command, **options):
            binds.append(options["bind_job"])
            return process

        with CasePaths(__file__).temporary_directory() as folder:
            log_path = Path(folder) / "lemonade.log"
            lemonade.start(
                Path(folder),
                1234,
                owned=True,
                launcher=launch,
                readiness=lambda *_args, **_kwargs: True,
                log_path_maker=lambda: log_path,
            )
            lemonade.start(
                Path(folder),
                1234,
                launcher=launch,
                readiness=lambda *_args, **_kwargs: True,
                log_path_maker=lambda: log_path,
            )
        self.assertEqual(binds, [True, False])


class LemonadeLauncherTests(unittest.TestCase):
    def __init__(self, methodName: str = "runTest") -> None:
        super().__init__(methodName)
        self.paths = CasePaths(__file__).new_run()
        self.config = self.paths.temp / "config.json"
        self.original = json.dumps(
            {"extra_models_dir": "", "log_level": "info", "port": 13305, "websocket_port": 9000}, indent=2
        )
        self.config.write_text(self.original, encoding="utf-8")

    def service(self):
        return replace(speech_cfg.LEMONADE_SERVICE, config=self.config)

    def settings(self) -> dict[str, object]:
        return json.loads(self.config.read_text(encoding="utf-8"))

    def test_run_config_points_the_server_at_our_weights_then_restores(self):
        output = self.paths.temp / "gguf"
        with lemonade.run_config(output, port=14001, service=self.service()):
            settings = self.settings()
            self.assertEqual(settings["extra_models_dir"], str(output))
            self.assertEqual(settings["port"], 14001)
            self.assertEqual(settings["websocket_port"], "auto")
            self.assertEqual(settings["log_level"], "info")
        self.assertEqual(self.config.read_text(encoding="utf-8"), self.original)

    def test_run_config_restores_after_a_failed_run(self):
        with (
            self.assertRaisesRegex(RuntimeError, "comparison failed"),
            lemonade.run_config(self.paths.temp / "gguf", service=self.service()),
        ):
            raise RuntimeError("comparison failed")
        self.assertEqual(self.config.read_text(encoding="utf-8"), self.original)

    def test_command_and_health_route_come_from_the_service_settings(self):
        service = self.service()
        self.assertEqual(lemonade._server_command(service=service), [str(service.exe), "--port", str(service.port)])
        self.assertEqual(lemonade._health_url(service=service), f"http://127.0.0.1:{service.port}/api/v0/health")
        self.assertEqual(lemonade._server_command(14002, service=service)[-1], "14002")

    def test_ready_needs_a_listening_port_and_an_answering_route(self):
        self.assertFalse(lemonade._ready(timeout_s=0.01, listening=lambda _port: False, answering=lambda _port: False))
        answers: list[int] = []
        self.assertFalse(
            lemonade._ready(
                timeout_s=0.2, listening=lambda _port: True, answering=lambda port: bool(answers.append(port))
            )
        )
        self.assertGreater(len(answers), 0)
        self.assertTrue(lemonade._ready(timeout_s=1, listening=lambda _port: True, answering=lambda _port: True))


if __name__ == "__main__":
    unittest.main()
