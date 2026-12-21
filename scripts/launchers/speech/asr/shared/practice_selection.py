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


class Selection:
    def __init__(
        self,
        engine: profile_cfg.AsrStartupEngine | None = None,
        tts: str | None = None,
        llm=None,
        *,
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
        if corrections:
            self.error = "; ".join(corrections)

    def catalog(self) -> dict[str, Any]:
        """Catalog with active picks, plain workbench defaults and independent practice defaults."""
        return {
            "asr": self._providers.asr(),
            "tts": self._providers.tts(),
            "llm": self._providers.llm(),
            "selected": {"asr": self.engine.value, "tts": self.tts, "llm": self.llm},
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

    def select(self, value):
        if not isinstance(value, dict):
            raise ValueError("Speech setup must be an object")
        with self.lock:
            if self.active > 1 or self.pending:
                raise RuntimeError("Another request is active; retry after it completes")
            catalog = self.catalog()
            for kind in ("asr", "tts"):
                row = next((row for row in catalog[kind] if row["id"] == value.get(kind)), None)
                if row is None or not row["available"]:
                    raise ValueError(f"Unavailable {kind} selection")
            if "llm" in value:
                row = next((row for row in catalog.get("llm", []) if row["id"] == value["llm"]), None)
                if row is None or not row["available"]:
                    raise ValueError("Unavailable llm selection")
            self.pending = {"asr": value["asr"], "tts": value["tts"]}
            if "llm" in value:
                self.pending["llm"] = value["llm"]
            return self.pending
