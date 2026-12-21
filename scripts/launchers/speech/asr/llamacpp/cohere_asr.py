"""Cohere Transcribe 2.0 through llama.cpp, independent of the chat consumer."""

from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.speech.asr.llamacpp import module_api
from scripts.launchers.speech.asr.llamacpp.llama_audio import LlamaAudioBackend

BACKEND = LlamaAudioBackend(speech_cfg.LLAMACPP_COHERE_ASR, alias="cohere-asr", label="Cohere ASR")

url, ready, command, matching_server, start = module_api.bind(BACKEND, globals())
