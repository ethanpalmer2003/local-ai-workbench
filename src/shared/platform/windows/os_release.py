"""Windows host release identity: no Ubuntu release follows on this target."""

__all__ = ["ubuntu_release_version"]


def ubuntu_release_version() -> str | None:
    """Windows follows no Ubuntu release."""
    return None
