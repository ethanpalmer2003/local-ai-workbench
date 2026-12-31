"""Usage percentages for every configured nonlocal coding-agent key.

Each provider row carries one monthly percentage plus optional shorter windows. Keys stay in the
environment: only the env var name and whether it is set are returned.
"""

import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import TypedDict
from urllib.parse import urlsplit

import requests

from scripts.config.coding_agent import clients as coding_clients

TIMEOUT_S = 10
PLAN_NAMES = {
    "individual-go": "Go",
    "individual-go-v1": "Go",
    "individual-goat": "GOAT",
    "individual-pro": "Pro",
    "individual-pro-v1": "Pro",
    "individual-provider": "Provider",
    "individual-max": "Max",
    "individual-ultra": "Ultra",
    "teams-pro": "Teams Pro",
}


class UsageWindow(TypedDict):
    id: str
    label: str
    percent: float | None
    resets_at: str | None


class UsageRow(TypedDict):
    id: str
    label: str
    key_env: str
    configured: bool
    status: str
    percent: float | None
    windows: list[UsageWindow]
    detail: str


RequestFn = Callable[..., requests.Response]


def _mapping(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _percent(used: object, total: object) -> float | None:
    amount = _number(used)
    cap = _number(total)
    if amount is None or cap is None or cap <= 0:
        return None
    return round(max(0.0, min(100.0, amount / cap * 100.0)), 1)


def _windows_max(windows: list[UsageWindow]) -> float | None:
    values = [item["percent"] for item in windows if item["percent"] is not None]
    return max(values) if values else None


def _configured_key_env(provider: coding_clients.NonlocalProviderSettings) -> str:
    for name in provider.key_envs:
        if os.environ.get(name):
            return name
    return " / ".join(provider.key_envs)


def _error_text(error: Exception) -> str:
    message = str(error).strip() or type(error).__name__
    return message[:120]


def _fetch_json(
    request: RequestFn, url: str, key: str, params: dict[str, str] | None = None
) -> tuple[object | None, str]:
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    try:
        response = request(url, headers=headers, params=params, timeout=TIMEOUT_S)
    except requests.RequestException as error:
        return None, _error_text(error)
    if response.status_code >= 400:
        return None, f"HTTP {response.status_code}"
    try:
        return response.json(), ""
    except ValueError:
        return None, "invalid JSON"


def _origin(base_url: str) -> str:
    parts = urlsplit(base_url)
    return f"{parts.scheme}://{parts.netloc}"


def _openrouter_row(provider: coding_clients.NonlocalProviderSettings, key: str, request: RequestFn) -> UsageRow:
    base = _row(provider, key, "ok")
    url = f"{provider.base_url.rstrip('/')}/key"
    payload, error = _fetch_json(request, url, key)
    if error:
        return _failed(base, error)
    data = _mapping(_mapping(payload).get("data"))
    budget = _mapping(data.get("effective_budget"))
    usage = _number(data.get("usage"))
    if usage is None:
        usage = _number(budget.get("spend_usd"))
    limit = _number(data.get("limit"))
    if limit is None or limit <= 0:
        limit = _number(budget.get("limit_usd"))
    percent = _percent(usage, limit)
    if percent is not None:
        base["percent"] = percent
    if usage is not None and limit is not None:
        base["detail"] = f"${usage:.2f} / ${limit:.2f}"
    return base


def _opencode_windows(usage: dict[str, object]) -> list[UsageWindow]:
    windows: list[UsageWindow] = []
    for name in ("rolling", "weekly", "monthly"):
        item = _mapping(usage.get(name))
        percent = _number(item.get("percent"))
        if percent is None:
            continue
        windows.append(
            {
                "id": name,
                "label": name,
                "percent": round(max(0.0, min(100.0, percent)), 1),
                "resets_at": _text(item.get("resetsAt")) or None,
            }
        )
    return windows


def _opencode_row(provider: coding_clients.NonlocalProviderSettings, key: str, request: RequestFn) -> UsageRow:
    base = _row(provider, key, "ok")
    url = f"{_origin(provider.base_url)}/zen/go/v1/usage"
    payload, error = _fetch_json(request, url, key)
    if error:
        return _failed(base, error)
    usage = _mapping(_mapping(payload).get("usage"))
    windows = _opencode_windows(usage)
    if not windows:
        return _failed(base, "no usage data")
    monthly = next(
        (item["percent"] for item in windows if item["id"] == "monthly" and item["percent"] is not None), None
    )
    base["percent"] = monthly if monthly is not None else _windows_max(windows)
    base["windows"] = [item for item in windows if item["id"] != "monthly"]
    if any(item["percent"] is not None and item["percent"] >= 100 for item in windows):
        base["status"] = "limited"
    return base


def _commandcode_windows(credits: dict[str, object]) -> list[UsageWindow]:
    limits = _mapping(credits.get("windowLimits"))
    windows: list[UsageWindow] = []
    for name, label in (("fiveHour", "5h"), ("weekly", "7d")):
        item = _mapping(limits.get(name))
        percent = _percent(item.get("used"), item.get("cap"))
        if percent is None:
            continue
        reset = item.get("resetAt")
        windows.append(
            {"id": name, "label": label, "percent": percent, "resets_at": str(reset) if reset is not None else None}
        )
    return windows


def _commandcode_row(provider: coding_clients.NonlocalProviderSettings, key: str, request: RequestFn) -> UsageRow:
    base = _row(provider, key, "ok")
    origin = _origin(provider.base_url)
    who, _ = _fetch_json(request, f"{origin}/v1/whoami?limits=1", key)
    org = _text(_mapping(_mapping(who).get("org")).get("id"))
    credits_payload, credits_error = _fetch_json(request, f"{origin}/v1/billing/credits", key)
    if credits_error:
        return _failed(base, credits_error)
    credits = _mapping(_mapping(credits_payload).get("credits"))
    remaining = sum(
        value or 0.0
        for value in (
            _number(credits.get("monthlyCredits")),
            _number(credits.get("purchasedCredits")),
            _number(credits.get("freeCredits")),
        )
    )
    subscriptions, _ = _fetch_json(request, f"{origin}/v1/billing/subscriptions", key)
    subscription = _mapping(_mapping(subscriptions).get("data"))
    plan_id = _text(subscription.get("planId"))
    plan = PLAN_NAMES.get(plan_id, plan_id)
    params: dict[str, str] = {}
    if org:
        params["orgId"] = org
    period_start = _text(subscription.get("currentPeriodStart"))
    if period_start:
        params["since"] = period_start
    summary_payload, summary_error = _fetch_json(request, f"{origin}/v1/usage/summary", key, params)
    windows = _commandcode_windows(_mapping(credits_payload))
    if summary_error:
        base["percent"] = _windows_max(windows)
        base["windows"] = windows
        base["status"] = "error"
        base["detail"] = summary_error
        return base
    summary = _mapping(summary_payload)
    spent = _number(summary.get("totalCredits"))
    if spent is None:
        spent = _number(summary.get("totalCost"))
    if spent is None:
        spent = 0.0
    total = spent + remaining
    percent = _percent(spent, total)
    base["percent"] = percent
    base["windows"] = windows
    if percent is not None:
        base["detail"] = f"{plan} · ${spent:.2f} / ${total:.2f}" if plan else f"${spent:.2f} / ${total:.2f}"
    elif plan:
        base["detail"] = plan
    return base


def _row(provider: coding_clients.NonlocalProviderSettings, key: str | None, status: str) -> UsageRow:
    return {
        "id": provider.provider,
        "label": provider.label,
        "key_env": _configured_key_env(provider),
        "configured": bool(key),
        "status": status,
        "percent": None,
        "windows": [],
        "detail": "",
    }


def _failed(row: UsageRow, detail: str) -> UsageRow:
    row["status"] = "error"
    row["detail"] = detail
    return row


def _provider_row(provider: coding_clients.NonlocalProviderSettings, request: RequestFn) -> UsageRow:
    key = provider.available_key()
    if not key:
        return _row(provider, key, "missing key")
    if provider.provider == "openrouter":
        return _openrouter_row(provider, key, request)
    if provider.provider == "opencode-go":
        return _opencode_row(provider, key, request)
    if provider.provider == "commandcode":
        return _commandcode_row(provider, key, request)
    return _row(provider, key, "unknown provider")


_usage_cache: tuple[float, list[UsageRow]] | None = None
USAGE_CACHE_TTL_S = 30.0


def usage(request_fn: RequestFn | None = None) -> dict[str, object]:
    """Every configured provider's percentage usage. missing keys stay listed without a request."""
    global _usage_cache
    providers = list(coding_clients.NONLOCAL_PROVIDERS.values())
    if request_fn is not None:
        rows = [_provider_row(provider, request_fn) for provider in providers]
        return {"providers": rows}
    now = time.monotonic()
    if _usage_cache is not None and now - _usage_cache[0] < USAGE_CACHE_TTL_S:
        return {"providers": _usage_cache[1]}
    with ThreadPoolExecutor(max_workers=len(providers) or 1) as pool:
        rows = list(pool.map(lambda provider: _provider_row(provider, requests.get), providers))
    _usage_cache = (now, rows)
    return {"providers": rows}
