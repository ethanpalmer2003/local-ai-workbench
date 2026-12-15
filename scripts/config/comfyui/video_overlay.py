"""One owner for the local overlay's saved video workflow overrides."""

from scripts.config import local_overlay


def prompt() -> str:
    """Overlay prompt replacement for saved video workflows."""
    return local_overlay.setting("video.prompt", "")


def negative_prompt() -> str:
    """Overlay negative prompt replacement for saved video workflows."""
    return local_overlay.setting("video.negative", "")


def prompt_append() -> str:
    """Overlay positive prompt suffix for saved video workflows."""
    return local_overlay.setting("video.prompt_append", "")


def negative_append() -> str:
    """Overlay negative prompt suffix for saved video workflows."""
    return local_overlay.setting("video.negative_append", "")


def image() -> str:
    """Overlay input image name for saved video workflows."""
    return local_overlay.setting("video.image", "")
