"""Linux execution-context facts: no Windows token exists on this target."""

__all__ = ["execution_token"]


def execution_token() -> dict[str, bool] | None:
    """Return no process-token record on Linux."""
    return None
