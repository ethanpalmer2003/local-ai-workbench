"""Validated speech-setup switching. The launcher covers process changes after gateway shutdown."""

import threading
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.llamacpp import chat_models
from scripts.launchers.speech.asr.shared import practice_asr, practice_models, stages


@dataclass(frozen=True)
class CatalogProviders:
    asr: Callable[[], list[dict[str, Any]]]
    tts: Callable[[], list[dict[str, Any]]]
    llm: Callable[[], list[dict[str, Any]]]


def _media_rows(choices: tuple[tuple[str, str, str], ...]) -> list[dict[str, Any]]:
    rows = [
        {"id": key, "label": label, "framework": runtime, "runtime": runtime, "available": True, "reason": ""}
        for key, label, runtime in choices
    ]
    return sorted(rows, key=lambda row: row["label"].casefold())


class Selection:
    def __init__(
        self,
        engine: profile_cfg.AsrStartupEngine | None = None,
        tts: str | None = None,
        llm=None,
        *,
        image: str | None = None,
        videogen: str | None = None,
        providers: CatalogProviders | None = None,
    ):
        """One saved speech selection, validated against the current catalog.

        `llm` stays bare because the chat catalog declares an id as `str | bool`, so no single
        annotation fits both that caller and plain-id callers. A missing pick falls back to the
        plain workbench defaults. A saved selection can name a model the catalog no longer carries,
        such as a renamed quant. Refresh it from current catalog defaults and record the correction
        in `error` for the page and launcher log. Startup persists the corrected values so stale ids
        do not survive.
        """
        self._providers = (
            CatalogProviders(practice_asr.asr_models, practice_models.tts_models, chat_models.catalog)
            if providers is None
            else providers
        )
        self.engine = engine or profile_cfg.DEFAULT_ASR
        self.tts = tts or profile_cfg.DEFAULT_TTS
        self.llm = llm or profile_cfg.DEFAULT_LLM
        self.image = image or profile_cfg.DEFAULT_IMAGE_CHOICE
        self.videogen = videogen or profile_cfg.DEFAULT_VIDEO_CHOICE
        self.pending = None
        self.lock = threading.RLock()
        self.active = 0
        self.error: str | None = None
        corrections: list[str] = []
        if not any(row["id"] == self.llm for row in self._providers.llm()):
            default_llm = profile_cfg.DEFAULT_LLM
            corrections.append(
                f"Saved llm selection '{self.llm}' is no longer in the catalog. Using default '{default_llm}'."
            )
            self.llm = default_llm
        available_tts = {row["id"] for row in self._providers.tts() if row["available"]}
        if self.tts not in available_tts:
            default_tts = profile_cfg.DEFAULT_TTS
            corrections.append(
                f"Saved tts selection '{self.tts}' is not an installed catalog model. Using default '{default_tts}'."
            )
            self.tts = default_tts
        for kind, value, default, choices in (
            ("image", self.image, profile_cfg.DEFAULT_IMAGE_CHOICE, profile_cfg.IMAGE_CHOICES),
            ("videogen", self.videogen, profile_cfg.DEFAULT_VIDEO_CHOICE, profile_cfg.VIDEO_CHOICES),
        ):
            if value not in {key for key, _label, _runtime in choices}:
                corrections.append(
                    f"Saved {kind} selection '{value}' is not a configured choice. Using default '{default}'."
                )
                setattr(self, kind, default)
        if corrections:
            self.error = "; ".join(corrections)

    def catalog(self) -> dict[str, Any]:
        """Catalog with active picks, plain workbench defaults and independent practice defaults."""
        return {
            "asr": self._providers.asr(),
            "tts": self._providers.tts(),
            "llm": self._providers.llm(),
            "image": _media_rows(profile_cfg.IMAGE_CHOICES),
            "videogen": _media_rows(profile_cfg.VIDEO_CHOICES),
            "media_defaults": {
                "image": profile_cfg.IMAGE_GENERATION_DEFAULTS,
                "videogen": profile_cfg.VIDEO_GENERATION_DEFAULTS,
            },
            "selected": {
                "asr": self.engine.value,
                "tts": self.tts,
                "llm": self.llm,
                "image": self.image,
                "videogen": self.videogen,
            },
            "defaults": {"workbench": stages.plain_picks(), "practice": stages.multilingual_picks()},
            "test_tts": speech_cfg.AUDIOCPP_SERVICE.model,
            "error": self.error,
        }

    @contextmanager
    def request(self):
        with self.lock:
            self.active += 1
        try:
            yield
        finally:
            with self.lock:
                self.active -= 1

    @staticmethod
    def _known[T](rows: list[dict[str, Any]], value: T, kind: str) -> T:
        row = next((row for row in rows if row["id"] == value), None)
        if row is None or not row["available"]:
            raise ValueError(f"Unavailable {kind} selection")
        return value

    def select(self, value):
        if not isinstance(value, dict):
            raise ValueError("Speech setup must be an object")
        with self.lock:
            if self.active > 1 or self.pending:
                raise RuntimeError("Another request is active; retry after it completes")
            catalog = self.catalog()
            pending = {
                "asr": self._known(catalog["asr"], value.get("asr"), "asr"),
                "tts": self._known(catalog["tts"], value.get("tts"), "tts"),
            }
            for kind in ("llm", "image", "videogen"):
                if kind in value:
                    pending[kind] = self._known(catalog.get(kind, []), value[kind], kind)
            self.pending = pending
            return self.pending
