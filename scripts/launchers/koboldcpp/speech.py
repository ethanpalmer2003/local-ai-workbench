"""Speech endpoint the Kobold workflow serves: the selected practice TTS model and its request body."""

import json
from pathlib import Path

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.shared.media.text_processing import clean_speech_payload
from scripts.launchers.speech.asr.shared import practice_models
from scripts.launchers.speech.both.audiocpp.tts_server import audio_command as audio_command_impl
from scripts.launchers.speech.both.audiocpp.tts_server import audio_environment as audio_environment


def selected(service: speech_cfg.KoboldcppStartupServiceSettings | None = None) -> bool:
    current = speech_cfg.KOBOLDCPP_SERVICE if service is None else service
    return current.speech_engine != profile_cfg.KoboldcppSpeechStartupEngine.CONFIGURED


def _practice_spec() -> dict[str, object]:
    """The selected practice TTS model: one source for its id, family and weights."""

    return practice_models.tts_spec()


def family() -> str:
    return str(_practice_spec()["family"])


def audio_command(port: int, config_path: Path | None = None, backend: str = "cpu") -> list[str]:
    return audio_command_impl(port, _practice_spec(), config_path, backend=backend)


def speech_body(body: bytes) -> bytes:
    """Re-encode a page request for the AudioCpp proxy that serves the selected model.

    Supertonic takes a preset voice id and reads the language from the text. The proxy
      strips a top-level voice for non-clone models, so the request option carries it.
    """
    payload = json.loads(body)
    if not isinstance(payload, dict):
        raise ValueError("Speech request must be a JSON object")
    clean_speech_payload(payload, language=speech_cfg.AUDIOCPP_SPEECH.language)
    payload.update(model=str(_practice_spec()["id"]))
    for key in ("voice_ref", "reference_text", "instructions", "instruction"):
        payload.pop(key, None)
    options = payload.setdefault("options", {})
    if family() == "supertonic":
        payload.pop("voice", None)
        if isinstance(options, dict):
            options["voice_id"] = speech_cfg.SUPERTONIC_TTS.voice
    elif family() == "kokoro_tts":
        payload.setdefault("voice", speech_cfg.KOKORO_TTS.voice)
        if isinstance(options, dict):
            options.setdefault("language", speech_cfg.KOKORO_TTS.language)
    return json.dumps(payload).encode("utf-8")
