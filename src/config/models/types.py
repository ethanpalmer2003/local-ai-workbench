"""Shared model registry contract. Storage ownership is separate from runtime capabilities."""

from dataclasses import dataclass
from pathlib import Path

from src.config import project_config as project_cfg
from src.config.shared.adoption import COOLDOWN_DAYS


@dataclass(frozen=True)
class ModelDownload:
    """destination: Relative to project_cfg.DATA_DIR.

    source_page: Provenance page. May not be a direct downloadable file.
    filename: Destination relative to the component's models_dir.
    category: Catalog category, including the specific llm and tts families.
    speech_class: Declared TTS capability: none, fast-multilingual or voice-design.
    cooldown_days: Aged-revision window for Hub downloads. Nothing younger lands. the default is shared.
    """

    group: str
    label: str
    url: str | None
    destination: str
    notes: str = ""
    sha256: str | None = None
    source_page: str | None = None
    filename: str | None = None
    category: str = ""
    speech_class: str | None = None
    cooldown_days: int = COOLDOWN_DAYS

    def path_in(self, root: Path) -> Path:
        return root / self.destination

    @property
    def path(self) -> Path:
        return self.path_in(project_cfg.DATA_DIR)
