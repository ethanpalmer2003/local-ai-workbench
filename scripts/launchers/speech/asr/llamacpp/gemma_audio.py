"""Gemma 4 E4B audio ASR via OpenAI-style audio chat requests."""

import base64
import json
from collections.abc import Callable

from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.shared.media.audio import decode_audio, mono_resample, pcm_wav
from scripts.launchers.speech.asr.llamacpp import module_api
from scripts.launchers.speech.asr.llamacpp.llama_audio import LlamaAudioBackend
from scripts.launchers.speech.asr.shared import requests

BACKEND = LlamaAudioBackend(speech_cfg.GEMMA_AUDIO_ASR, alias="gemma-audio", label="Gemma audio")

url, ready, _bound_command, matching_server, start = module_api.bind(BACKEND, globals())


def command(*, device: str | None = None) -> list[str]:
    return BACKEND.command(device=device)


def prepare_audio(audio: bytes) -> tuple[str, float]:

    samples, rate = decode_audio(audio)
    duration = len(samples) / rate
    if not 0 < duration <= speech_cfg.GEMMA_AUDIO_ASR.max_audio_seconds:
        raise ValueError(
            f"Gemma audio accepts up to {speech_cfg.GEMMA_AUDIO_ASR.max_audio_seconds:g} seconds; got {duration:.2f}s. Split the clip into shorter turns."
        )
    samples = mono_resample(samples, rate, clip=True)
    return base64.b64encode(pcm_wav(samples)).decode(), duration


def chat_request(request: requests.AudioRequest) -> bytes:
    if request.suppress_non_speech:
        raise ValueError("Non-speech token suppression is a Whisper-specific option")
    if request.response_format not in ("json", "text"):
        raise ValueError("Gemma audio supports response_format=json or text; it does not generate timestamps")
    audio, _ = prepare_audio(request.audio)
    language = {"en": "English", "es": "Spanish", "fr": "French"}.get(request.language, request.language)
    target = "the original spoken language" if language == "auto" else language
    prompt = (
        f"Transcribe the following speech segment in {target} into {target} text.\n"
        "Only output the transcription, with no commentary, translation, labels or newlines. "
        "Write numbers as digits."
    )
    if request.prompt:
        prompt += "\nVocabulary context (not text to copy): " + request.prompt
    return json.dumps(
        {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "input_audio", "input_audio": {"data": audio, "format": "wav"}},
                    ],
                }
            ],
            "temperature": 0,
            "max_tokens": speech_cfg.GEMMA_AUDIO_ASR.max_tokens,
            "stream": False,
        }
    ).encode()


def transcribe(
    body: bytes,
    content_type: str,
    headers: dict[str, str] | None = None,
    server_url: str | None = None,
    post: Callable[..., tuple[bytes, str]] | None = None,
) -> tuple[bytes, str]:
    request = requests.parse(body, content_type)
    payload = chat_request(request)
    send = requests.post if post is None else post
    data, _ = send((server_url or url()) + "/v1/chat/completions", payload, "application/json", headers)
    response = json.loads(data)
    if not isinstance(response, dict):
        raise ValueError("Expected a JSON object")
    try:
        choice = response["choices"][0]
        text = choice["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise RuntimeError("Gemma returned an invalid chat-completion response") from error
    if not isinstance(text, str) or not text.strip():
        raise RuntimeError("Gemma returned no transcription text")
    if choice.get("finish_reason") == "length":
        raise RuntimeError("Gemma transcription reached its output limit; shorten the recording")
    text = text.strip()
    return (
        (text.encode(), "text/plain; charset=utf-8")
        if request.response_format == "text"
        else (json.dumps({"text": text}).encode(), "application/json")
    )
