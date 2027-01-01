"""Default framework for each model category, from the framework taxonomy for this OS."""

from src.config.shared.framework_taxonomy import PURPOSES, default_framework
from src.shared.platform.selection import TARGET

DEFAULT_FRAMEWORKS: dict[str, str | None] = {purpose: default_framework(purpose, TARGET) for purpose in PURPOSES}
