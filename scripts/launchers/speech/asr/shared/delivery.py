"""Capability-aware delivery plans. VAD segmentation is not labeled true streaming."""

import json
from collections.abc import Callable
from typing import Any

from scripts.config.shared import speech_delivery
from scripts.launchers.proxy_util import read_request_body, send_bytes, send_json_error
from scripts.launchers.speech.asr.shared import practice_models


def _asr_plan(engine, values=None):
    return speech_delivery.asr_plan(engine.value, values)


def tts_plan(*, spec=None, values=None, model_id=None):
    return practice_models.delivery_plan(spec=spec, values=values, model_id=model_id)


def plans(controls):
    return {
        "asr": _asr_plan(controls.engine),
        "llm": speech_delivery.resolve("llm", controls.llm, ["streaming", "whole"]),
        "tts": tts_plan(),
        "overrides": speech_delivery.overrides(),
    }


def route(handler, method, path, controls, *, body_reader=None, error_sender=None, save=None):
    if path != "/workspace/delivery" or controls is None:
        return False

    read_body = read_request_body if body_reader is None else body_reader
    send_error = send_json_error if error_sender is None else error_sender
    persist: Callable[..., Any] = speech_delivery.save if save is None else save
    try:
        if method == "POST":
            value = json.loads(read_body(handler))
            if not isinstance(value, dict):
                raise ValueError("Delivery selection must be an object")
            kind, model = value.get("stage"), value.get("model")
            rows = controls.catalog().get(kind, []) if kind in ("asr", "llm", "tts") else []
            if not any(row["id"] == model for row in rows):
                raise ValueError("Choose a registered model for the delivery override")
            persist(kind, model, value.get("mode"))
        elif method != "GET":
            raise ValueError("Use GET or POST")
        send_bytes(handler, 200, json.dumps(plans(controls)).encode(), "application/json")
    except (ValueError, TypeError) as error:
        send_error(handler, 400, str(error), "invalid_request_error")
    return True
