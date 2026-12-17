"""A reused service identity must not crash when its process exits between the port probe and the read."""

import unittest
from types import SimpleNamespace

from scripts.launchers.runtime import service_identity


class EndpointIdentityTests(unittest.TestCase):
    def test_a_listening_process_contributes_its_start_time(self):
        identity = service_identity.endpoint_identity(
            8080,
            "model",
            listening=lambda _port: {7},
            process_factory=lambda _pid: SimpleNamespace(create_time=lambda: 12.5),
        )
        self.assertEqual(identity, "model:[(7, 12.5)]")

    def test_a_process_that_exits_during_the_check_leaves_no_identity(self):
        def gone(_pid: int):
            raise service_identity.psutil.NoSuchProcess(7)

        identity = service_identity.endpoint_identity(8080, "model", listening=lambda _port: {7}, process_factory=gone)
        self.assertEqual(identity, "")

    def test_no_listener_is_an_empty_identity(self):
        identity = service_identity.endpoint_identity(8080, "model", listening=lambda _port: set())
        self.assertEqual(identity, "")


if __name__ == "__main__":
    unittest.main()
