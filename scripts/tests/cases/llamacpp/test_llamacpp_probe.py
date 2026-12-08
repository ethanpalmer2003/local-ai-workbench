"""A llama.cpp probe starts through the launcher, reports one request, and stops its own server."""

import io
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from scripts.launchers.llamacpp import llamacpp
from scripts.launchers.llamacpp.llamacpp import LlamaConfig


class _Response:
    status_code = 200

    def json(self) -> dict[str, object]:
        return {
            "choices": [{"message": {"content": "A calm sea."}}],
            "usage": {"completion_tokens": 4},
            "timings": {"predicted_per_second": 42.0, "draft_n": 6, "draft_n_accepted": 4},
        }


class LlamaProbeTests(unittest.TestCase):
    def _conf(self) -> LlamaConfig:
        return LlamaConfig("qwen4", port=18511)

    def test_a_successful_probe_reports_the_reply_and_stops_the_server(self):
        conf = self._conf()
        with (
            patch.object(llamacpp, "launch", return_value=SimpleNamespace(pid=11)),
            patch.object(llamacpp, "kill_process_tree") as killed,
            patch.object(llamacpp.requests, "post", return_value=_Response()),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(llamacpp.probe(conf), 0)
        self.assertIn("[OK] qwen4: 4 tokens, 42.0 tok/s", output.getvalue())
        self.assertIn("draft 6 tokens, 4 accepted", output.getvalue())
        killed.assert_called_once_with(11, ports=conf.port)

    def test_a_server_that_does_not_start_is_one_failure_line(self):
        with (
            patch.object(llamacpp, "launch", side_effect=TimeoutError("no ready")),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(llamacpp.probe(self._conf()), 1)
        self.assertIn("[FAIL] qwen4 did not start", output.getvalue())


if __name__ == "__main__":
    unittest.main()
