"""Report the host execution context without claiming to detect every sandbox policy."""

import argparse
import json
import os
from typing import TypedDict

from scripts.shared.platform import api as platform_api


class ExecutionContext(TypedDict):
    """The host facts recorded beside evidence."""

    platform: str
    process_id: int
    host_token: dict[str, bool] | None
    policy_note: str


def execution_context() -> ExecutionContext:
    """Read the current process identity and any OS-provided token flags."""
    return {
        "platform": platform_api.python_platform(),
        "process_id": os.getpid(),
        "host_token": platform_api.execution_token(),
        "policy_note": "Token flags do not describe all filesystem or network restrictions; consult the active tool "
        "policy.",
    }


def require_native_execution(application: str) -> ExecutionContext:
    """Refuse a native launch when the host token reports a blocking sandbox."""
    context = execution_context()
    refusal = platform_api.sandbox_refusal(application, context["host_token"])
    if refusal:
        raise RuntimeError(refusal)
    return context


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    print(json.dumps(execution_context(), indent=2))
