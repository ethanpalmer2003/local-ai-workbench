"""Context sizes the screens share, so one default means one number everywhere."""

QUICK = 32768
REPO_LIGHT = 131072
REPO_MEDIUM = 262144
REPO_HEAVY = 524288
REPO_WORK = REPO_LIGHT
LADDER = (QUICK, REPO_LIGHT, REPO_MEDIUM, REPO_HEAVY)
CHAT = 16384
PRACTICE = 16384
ASR_LITE = 8192


def model_context(category: str) -> int | None:
    """Assumed context for LLM rows. non-LLM rows use their own defaults."""
    if category.startswith("llm-coding"):
        return REPO_WORK
    if category in ("llm-chat", "llm-multilingual"):
        return CHAT
    return None
