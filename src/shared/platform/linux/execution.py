"""Linux execution-context facts: no Windows token exists on this target."""

from collections.abc import Mapping

__all__ = ["execution_token", "execution_token_summary", "sandbox_refusal"]


def execution_token() -> dict[str, bool] | None:
    """Return no process-token record on Linux."""
    return None


def execution_token_summary(token: Mapping[str, bool] | None) -> tuple[str, bool]:
    """Linux exposes no process-token flags and carries no token-based sandbox refusal."""
    del token
    return "no host process-token flags", False


def sandbox_refusal(application: str, token: Mapping[str, bool] | None) -> str:
    """Linux has no AppContainer token refusal."""
    del application, token
    return ""
