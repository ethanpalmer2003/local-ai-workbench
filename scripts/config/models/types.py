"""Shared model registry contract. Storage ownership is separate from runtime capabilities."""

from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg


@dataclass(frozen=True)
class ModelDownload:
    """destination: Relative to project_cfg.DATA_DIR.

    source_page: Provenance page. May not be a direct downloadable file.

    filename: Destination relative to the component's models_dir.

    category: Catalog module key: llm/asr/tts/image/embedding.

    speech_class: Declared TTS capability: none, fast-multilingual or voice-design.
    """

    group: str
    label: str
    url: str | None
    destination: str
    in_use: bool = False
    notes: str = ""
    sha256: str | None = None
    roles: tuple[str, ...] = ()
    source_page: str | None = None
    filename: str | None = None
    category: str = ""
    speech_class: str | None = None

    @property
    def path(self) -> Path:
        return project_cfg.DATA_DIR / self.destination
