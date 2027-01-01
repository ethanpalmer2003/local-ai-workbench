import json
import os
import unittest
from typing import Any, cast
from unittest import mock

from src.launchers.workbench import nonlocal_usage

KEY_ENVS = (
    "OPENROUTER_API_KEY",
    "OPENROUTER_KEY",
    "OPENCODE_API_KEY",
    "OPENCODE_KEY",
    "COMMANDCODE_KEY",
    "COMMANDCODE_API_KEY",
)


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


def _env(keys):
    base = {name: value for name, value in os.environ.items() if name not in KEY_ENVS}
    base.update(keys)
    return base


class NonlocalUsageTests(unittest.TestCase):
    def test_each_configured_provider_reports_percentages_and_hidden_keys(self):
        def request(url, **_kwargs):
            if url.endswith("/api/v1/key"):
                return FakeResponse(
                    {
                        "data": {
                            "limit": 10,
                            "usage": 5.09,
                            "effective_budget": {
                                "limit_usd": 10,
                                "spend_usd": 5.09,
                                "resets_at": "2027-01-01T00:00:00Z",
                            },
                        }
                    }
                )
            if url.endswith("/zen/go/v1/usage"):
                return FakeResponse(
                    {
                        "usage": {
                            "rolling": {"status": "ok", "percent": 0, "resetsAt": "2026-12-28T13:56:23Z"},
                            "weekly": {"status": "ok", "percent": 12, "resetsAt": "2027-01-04T00:00:00Z"},
                            "monthly": {"status": "rate-limited", "percent": 100, "resetsAt": "2027-01-07T04:31:03Z"},
                        }
                    }
                )
            if "/v1/whoami" in url:
                return FakeResponse({"success": True, "org": {"id": "org-1"}})
            if url.endswith("/v1/billing/credits"):
                return FakeResponse(
                    {
                        "credits": {"monthlyCredits": 63.5, "purchasedCredits": 0, "freeCredits": 0},
                        "windowLimits": {
                            "fiveHour": {"used": 1, "cap": 10, "resetAt": 1000},
                            "weekly": {"used": 7, "cap": 35, "resetAt": 2000},
                        },
                    }
                )
            if url.endswith("/v1/billing/subscriptions"):
                return FakeResponse(
                    {
                        "success": True,
                        "data": {"planId": "individual-goat", "currentPeriodStart": "2026-12-01T00:00:00Z"},
                    }
                )
            if url.endswith("/v1/usage/summary"):
                return FakeResponse({"totalCredits": 6.5, "totalCost": 6.5})
            raise AssertionError(url)

        env = _env(
            {
                "OPENROUTER_KEY": "openrouter-secret",
                "OPENCODE_KEY": "opencode-secret",
                "COMMANDCODE_KEY": "commandcode-secret",
            }
        )
        with mock.patch.dict(os.environ, env, clear=True):
            payload = cast(dict[str, Any], nonlocal_usage.usage(request_fn=cast(Any, request)))
        rows = {row["id"]: row for row in payload["providers"]}
        self.assertEqual(rows["openrouter"]["percent"], 50.9)
        self.assertEqual(rows["openrouter"]["detail"], "$5.09 / $10.00")
        self.assertEqual(rows["openrouter"]["key_env"], "OPENROUTER_KEY")
        self.assertEqual(rows["opencode-go"]["percent"], 100.0)
        self.assertEqual(rows["opencode-go"]["status"], "limited")
        self.assertEqual(rows["openrouter"]["windows"], [])
        self.assertEqual([window["label"] for window in rows["opencode-go"]["windows"]], ["rolling", "weekly"])
        self.assertEqual(rows["commandcode"]["percent"], 9.3)
        self.assertEqual(rows["commandcode"]["detail"], "GOAT · $6.50 / $70.00")
        self.assertEqual([window["percent"] for window in rows["commandcode"]["windows"]], [10.0, 20.0])
        rendered = json.dumps(payload)
        for secret in ("openrouter-secret", "opencode-secret", "commandcode-secret"):
            self.assertNotIn(secret, rendered)

    def test_missing_keys_are_listed_without_requests(self):
        def request(*_args, **_kwargs):
            raise AssertionError("missing keys must not make requests")

        with mock.patch.dict(os.environ, _env({}), clear=True):
            payload = cast(dict[str, Any], nonlocal_usage.usage(request_fn=cast(Any, request)))
        self.assertEqual([row["status"] for row in payload["providers"]], ["missing key", "missing key", "missing key"])
        self.assertTrue(all(not row["configured"] and row["percent"] is None for row in payload["providers"]))

    def test_failed_request_reports_http_status_without_crashing(self):
        with mock.patch.dict(os.environ, _env({"OPENROUTER_KEY": "secret"}), clear=True):
            payload = cast(
                dict[str, Any],
                nonlocal_usage.usage(request_fn=cast(Any, lambda *_a, **_k: FakeResponse({}, status_code=401))),
            )
        row = payload["providers"][0]
        self.assertEqual(row["status"], "error")
        self.assertEqual(row["detail"], "HTTP 401")
        self.assertIsNone(row["percent"])
