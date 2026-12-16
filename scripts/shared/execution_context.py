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
    windows_token: dict[str, bool] | None
    policy_note: str


def execution_context() -> ExecutionContext:
    """Read the current process identity and any OS-provided token flags."""
    return {
        "platform": platform_api.python_platform(),
        "process_id": os.getpid(),
        "windows_token": platform_api.execution_token(),
        "policy_note": "Token flags do not describe all filesystem or network restrictions; consult the active tool "
        "policy.",
    }


def require_native_execution(application: str) -> ExecutionContext:
    """Refuse a native launch when the host token reports an AppContainer sandbox."""
    context = execution_context()
    token = context["windows_token"]
    if token and token["app_container"]:
        message = f"{application} startup is unsupported in the Windows AppContainer sandbox for this workflow. "
        raise RuntimeError(message + "Run in a normal terminal or through approved execution outside the sandbox.")
    return context


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    print(json.dumps(execution_context(), indent=2))
