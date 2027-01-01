"""Single owner for speech page names, routes and the generated browser view table."""

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class SpeechPage:
    view: str
    workbench_id: str
    label: str
    route: str
    embedded: bool = False
    workbench_view: bool = True


SPEECH_PAGES: tuple[SpeechPage, ...] = (
    SpeechPage("comparison", "compare-tts", "Compare-TTS", "/compare-tts/", embedded=True),
    SpeechPage("test", "fullstacktest", "Full stack test", "/fullstacktest/"),
    SpeechPage("practice", "language-practice", "Language-Practice", "/language-practice/"),
    SpeechPage("settings", "modelsettings", "Model settings", "/modelsettings/", embedded=True, workbench_view=False),
)
BY_VIEW = {page.view: page for page in SPEECH_PAGES}


def page(view: str) -> SpeechPage:
    """One speech page by its internal view token."""
    return BY_VIEW[view]


def page_for_path(path: str) -> SpeechPage | None:
    """The speech page serving one URL path, with or without a trailing slash."""
    target = "/" + path.strip("/")
    return next((item for item in SPEECH_PAGES if item.route.rstrip("/") == target), None)


def workbench_views() -> tuple[dict[str, object], ...]:
    """Workbench test rows for every speech page shown as a tab."""
    return tuple(
        {"id": item.workbench_id, "label": item.label, "group": "tests", "renderer": "speech"}
        for item in SPEECH_PAGES
        if item.workbench_view
    )


def routes() -> dict[str, str]:
    """Workbench route keys and canonical speech page URLs."""
    return {item.workbench_id: item.route for item in SPEECH_PAGES}


def javascript() -> str:
    """Browser view table generated from the same registry."""
    rows = [
        {"view": item.view, "label": item.label, "route": item.route, "embedded": item.embedded}
        for item in SPEECH_PAGES
    ]
    return f"window.SPEECH_VIEWS = {json.dumps(rows, ensure_ascii=False)};\n"
