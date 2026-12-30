"""Serve the installed Kobold Lite with optional streaming audio playback.

the branch that offers the external API when nothing is
loaded. A future Lite may rename it
"""

import argparse
import difflib
import json
import re
from collections.abc import Callable
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar, Protocol
from urllib.parse import urlsplit

import requests

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers.koboldcpp import external_bridge, speech
from scripts.launchers.proxy_util import (
    ProxyHandlerMixin,
    ProxyRoute,
    RequestScope,
    ThreadedServer,
    build_forward_headers,
    forward_upstream_error,
    read_request_body,
    relay_stream,
    send_bytes,
    send_json_error,
    serve_proxy,
    start_proxy,
)
from scripts.launchers.speech.asr import selector as transcription
from scripts.launchers.speech.asr.shared import http_api, practice_models
from scripts.launchers.speech.asr.shared.streaming import live
from scripts.launchers.speech.both.audiocpp import audiocpp_catalog, tts_text_processing
from scripts.shared.wait import backend_unavailable

_UNSET = object()


def audio_delivery_plan(
    *, engine: profile_cfg.AsrStartupEngine | None | object = _UNSET, plan: dict[str, Any] | None = None
):
    (
        """The practice gateway's TTS plan and model id. Lite's own TTS cannot stream, so streaming needs the """
        """AudioCpp """
        """path."""
    )
    selected = speech_cfg.KOBOLDCPP_SERVICE.transcription_engine if engine is _UNSET else engine
    external = selected in profile_cfg.AUDIOCPP_ASR_ENGINES or speech.selected()
    resolved = practice_models.delivery_plan() if plan is None else plan
    return resolved if external else {**resolved, "mode": "whole", "supported": ["whole"]}


def speech_server(
    engine: profile_cfg.AsrStartupEngine | None,
    *,
    service: speech_cfg.KoboldcppStartupServiceSettings | None = None,
    audio_service: speech_cfg.AudiocppStartupRequestServiceSettings | None = None,
) -> str | None:
    """Where a recognizer's speech requests go. None keeps them on the upstream server."""
    if engine in profile_cfg.AUDIOCPP_ASR_ENGINES:
        from scripts.launchers.speech.both.audiocpp import asr

        return asr.url()
    if speech.selected(service):
        selected_audio = speech_cfg.AUDIOCPP_SERVICE if audio_service is None else audio_service
        return f"http://127.0.0.1:{selected_audio.internal_port}"
    return None


def _patch_local(html: str) -> tuple[str, str]:
    anchor = "\t\t\t\tfetch(sub_endpt, {"
    hook = """if (is_oai_tts && window.koboldAudioStream) {
                    sub_endpt = window.koboldAudioStream.speechEndpoint(sub_endpt);
                    if (window.koboldAudioStream.enabled()) {
                        if (audioTone !== null) {
                            payload._tone_tag = audioTone;
                        }
                        window.koboldAudioStream.speak(sub_endpt, payload, ttsheaders, do_download, do_embed_tts);
                        return;
                    }
                    payload.stream = false;
                    payload.response_format = 'wav';
                }
                """
    if html.count(anchor) != 1 or "function tts_speak_direct(" not in html:
        raise ValueError("Installed Lite's TTS code changed; streaming patch cannot be applied safely")
    html = html.replace(anchor, hook + anchor, 1)
    tone_anchor = "let narrateonlydialog = localsettings.narrate_only_dialog;"
    if html.count(tone_anchor) != 1:
        raise ValueError("Installed Lite's dialogue filter changed; tone patch cannot be applied safely")
    html = html.replace(
        tone_anchor, tone_anchor + "\n const audioTone = window.koboldAudioStream?.toneInstruction(text) ?? null;", 1
    )
    queue_anchor = "if(streamallowed && localsettings.tts_stream && !is_test)"
    if html.count(queue_anchor) != 1:
        raise ValueError("Installed Lite's speech queue changed; streaming patch cannot be applied safely")
    html = html.replace(
        queue_anchor,
        "if(streamallowed && (ssval === OAI_TTS_ID && window.koboldAudioStream?.enabled() ? window.koboldAudioStream.useTextQueue(localsettings.tts_stream) : localsettings.tts_stream) && !is_test)",
        1,
    )
    abort = "function abort_generation() {"
    if html.count(abort) != 1:
        raise ValueError("Installed Lite's abort handler changed; streaming patch cannot be applied safely")
    html = html.replace(abort, abort + "\n window.koboldAudioStream?.stop();", 1)
    split = 'tts_speak_input_queue = text2.split("\\n").map(chunk => chunk.trim()).filter(chunk => chunk.length > 0);'
    if html.count(split) != 1:
        raise ValueError("Installed Lite's narration splitter changed; streaming patch cannot be applied safely")
    html = html.replace(
        split,
        'tts_speak_input_queue = (ssval === OAI_TTS_ID && window.koboldAudioStream?.enabled()) ? window.koboldAudioStream.chunkText(text) : text2.split("\\n").map(chunk => chunk.trim()).filter(chunk => chunk.length > 0);',
        1,
    )
    plan = audio_delivery_plan()
    settings = json.dumps(
        {
            **audiocpp_catalog.streaming_defaults(speech_cfg.AUDIOCPP_SERVICE),
            "streaming_enabled": plan["mode"] == "streaming",
            "audioProxyPort": speech_cfg.AUDIOCPP_SERVICE.port,
            "tone_tags_supported": not speech.selected()
            and speech_cfg.AUDIOCPP_SERVICE.model in speech_cfg.BREEZE_MODELS
            and tts_text_processing.BREEZE_TONES.tags_enabled,
        }
    )
    return html, f"<script>window.koboldAudioSettings={settings};</script>"


def _replace_once(html: str, old: str, new: str) -> str:
    if html.count(old) != 1:
        raise ValueError(f"Installed Lite changed; expected one occurrence of {old!r}")
    return html.replace(old, new, 1)


def _patch_pr(html: str) -> str:
    """the page is reformatted upstream (blank lines, indentation), so the gap is matched, not spelled."""
    for old, new in (
        ("tts_stream: false,", "tts_stream: false,\n        tts_stream_audio: false,"),
        (
            'document.getElementById("tts_stream").checked = localsettings.tts_stream;',
            'document.getElementById("tts_stream").checked = localsettings.tts_stream;\n        document.getElementById("tts_stream_audio").checked = localsettings.tts_stream_audio;',
        ),
        (
            'localsettings.tts_stream = (document.getElementById("tts_stream").checked?true:false);',
            'localsettings.tts_stream = (document.getElementById("tts_stream").checked?true:false);\n        localsettings.tts_stream_audio = document.getElementById("tts_stream_audio").checked;',
        ),
    ):
        html = _replace_once(html, old, new)
    checkbox = '<input title="Narration Streaming" type="checkbox" id="tts_stream">'
    block = re.compile(re.escape(checkbox) + r"\s*</div>\s*</div>")
    if len(block.findall(html)) != 1:
        raise ValueError("Installed Lite changed; expected one Narration Streaming checkbox block")
    row = """
                        <div class="settinglabel" id="streamaudiodiv">
                            <div class="justifyleft" title="Play PCM/WAV or SSE speech while receiving it. Compressed audio waits for completion. OpenAI-compatible TTS only.">Stream audio</div>
                            <div class="push-right">
                                <input title="Stream Audio" type="checkbox" id="tts_stream_audio" onchange="window.koboldAudioPlayback?.stop()">
                            </div>
                        </div>"""
    html = block.sub(lambda match: match.group(0) + row, html, count=1)
    selected = 'const selectedTTS = document.getElementById("ttsselect").value;'
    html = _replace_once(
        html,
        selected,
        selected
        + "\n document.getElementById('streamaudiodiv').classList.toggle('hidden', selectedTTS != OAI_TTS_ID);",
    )
    anchor = "\t\t\t\tfetch(sub_endpt, {"
    hook = """if (is_oai_tts && (is_test ? document.getElementById('tts_stream_audio').checked : localsettings.tts_stream_audio)) {
                    window.koboldAudioPlayback.speak(sub_endpt, payload, ttsheaders, do_download, do_embed_tts);
                    return;
                }
                """
    return _replace_once(html, anchor, hook + anchor)


def streaming_assets(variant: str) -> tuple[Path, ...]:
    folder = Path(__file__).parent
    shared = (project_cfg.WORKBENCH_BROWSER_UI_DIR / "pcm_audio.js", folder / "kobold_audio.js")
    return shared + (folder / "kobold_streaming.js",) if variant == "local" else shared


NO_MODEL_GUARD = "localStorage.getItem('kaihordewebui_custom_oai_endpoint')"


def external_script(endpoint: str, model: str) -> str:
    """Point Lite's OpenAI-compatible provider at our llama.cpp server unless a stored choice exists.

    Seeding only an absent key matters: Lite keeps settings in localStorage per origin, so an
    unconditional write would undo a provider the user picked on every page load. Selecting the
    provider is the same work Lite's "No Models Loaded" dialog does when it is answered yes.
    """
    values = {"custom_oai_endpoint": endpoint, "custom_oai_key": "noop", "custom_oai_model": model}
    assignments = "".join(
        f"if(localStorage.getItem('kaihordewebui_{key}')===null)"
        f"localStorage.setItem('kaihordewebui_{key}',{json.dumps(value)});"
        for key, value in values.items()
    )
    select = (
        f"if({NO_MODEL_GUARD}){{window.addEventListener('load',function(){{try{{"
        "localflag=false;hide_popups();restore_endpoint_dropdowns();"
        "document.getElementById('customapidropdown').value='1';"
        "render_gametext(false);display_endpoint_container();"
        "koboldcpp_force_allow_endpoint_selector=true;"
        "}catch(e){}}});}}"
    )
    return f"<script>try{{{assignments}{select}}}catch(e){{}}</script>"


NO_MODEL_BRANCH = (
    "else if(localflag && no_txt_model && !koboldcpp_has_txt2img && !koboldcpp_has_vision && "
    "!koboldcpp_has_whisper && !koboldcpp_has_tts && !is_using_kcpp_with_admin())"
)


def guard_no_model_dialog(html: str) -> str:
    """Keep Lite's no-model dialog out of the way when an external provider is configured.

    Optional by design: the seeded provider already selects itself on load, so a Lite build without
    this exact branch loses only the suppression, not the connection.
    """
    if html.count(NO_MODEL_BRANCH) != 1:
        return html
    return html.replace(NO_MODEL_BRANCH, NO_MODEL_BRANCH[:-1] + " && !" + NO_MODEL_GUARD + ")")


def patch_lite(html: str, variant: str = "local", external: tuple[str, str] | None = None) -> str:
    if variant not in ("local", "pr"):
        raise ValueError(f"Unknown Lite streaming variant: {variant}")
    html = guard_no_model_dialog(html)
    if variant == "local":
        html, settings_script = _patch_local(html)
    else:
        html, settings_script = _patch_pr(html), ""
        anchor = "function abort_generation() {"
        html = _replace_once(html, anchor, anchor + "\n window.koboldAudioPlayback?.stop();")
    restart = "function restart_new_game(save = true, keep_memory = false) {"
    html = _replace_once(html, restart, restart + "\n window.koboldAudioPlayback?.stop();")
    scripts = settings_script + "".join(f'<script src="{asset.name}"></script>' for asset in streaming_assets(variant))
    if external is not None:
        scripts = external_script(*external) + scripts
    return _replace_once(html, "</body>", scripts + "</body>")


def _file_diff(original: str, patched: str, source: str, target: str) -> str:
    lines = difflib.unified_diff(original.splitlines(True), patched.splitlines(True), fromfile=source, tofile=target)
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines)


def export_diff(original: str, variant: str) -> str:
    diff = _file_diff(original, patch_lite(original, variant), "a/index.html", "b/index.html")
    for asset in streaming_assets(variant):
        diff += _file_diff("", asset.read_text(encoding="utf-8"), "/dev/null", f"b/{asset.name}")
    return diff


def preview_html(original: str, variant: str) -> str:
    html = patch_lite(original, variant)
    for asset in streaming_assets(variant):
        code = asset.read_text(encoding="utf-8").replace("</script", "<\\/script")
        html = html.replace(f'<script src="{asset.name}"></script>', f"<script>{code}</script>")
    show = (
        "document.getElementById('kas-panel').hidden = false;"
        if variant == "local"
        else """
        display_settings(); display_settings_tab(3);
        document.getElementById('ttsselect').value = OAI_TTS_ID; toggle_tts_mode();
        document.getElementById('streamaudiodiv').scrollIntoView({block: 'center'});
    """
    )
    return html.replace(
        "</body>",
        f"""<script>
        window.addEventListener('load', () => {{
            document.title = 'Lite streaming preview - {variant}';
            {show}
        }});
    </script></body>""",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--speech-engine", choices=[engine.value for engine in profile_cfg.KoboldcppSpeechStartupEngine]
    )
    parser.add_argument("--transcription-engine", choices=[engine.value for engine in profile_cfg.AsrStartupEngine])
    parser.add_argument("--export-diff", type=Path, help="export a standalone Lite patch against the installed UI")
    parser.add_argument(
        "--export-html", type=Path, help="export a self-contained UI preview with its streaming controls open"
    )
    parser.add_argument("--source-file", type=Path, help="use a saved unmodified Lite page when exporting")
    parser.add_argument(
        "--variant", choices=("local", "pr"), default="local", help="detailed local panel or single-toggle PR"
    )
    parser.add_argument("--external-endpoint", help="OpenAI-compatible base URL the page should point at")
    parser.add_argument("--external-model", help="model name the page should request from that endpoint")
    args = parser.parse_args()
    if args.speech_engine:
        speech_cfg.KOBOLDCPP_SERVICE.speech_engine = profile_cfg.KoboldcppSpeechStartupEngine(args.speech_engine)
    if args.transcription_engine:
        speech_cfg.KOBOLDCPP_SERVICE.transcription_engine = profile_cfg.AsrStartupEngine(args.transcription_engine)
    upstream = f"http://127.0.0.1:{speech_cfg.KOBOLDCPP_KCPPS_ARGS['port']}"
    if args.export_diff or args.export_html:
        if args.source_file:
            original = args.source_file.read_text(encoding="utf-8")
        else:
            export = requests.get(upstream, timeout=10)
            export.raise_for_status()
            original = export.text
        for target, content in (
            (args.export_diff, export_diff(original, args.variant) if args.export_diff else None),
            (args.export_html, preview_html(original, args.variant) if args.export_html else None),
        ):
            if target and content is not None:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8", newline="\n")
                print(target)
        return

    run_proxy(
        args.variant,
        external=(args.external_endpoint, args.external_model)
        if args.external_endpoint and args.external_model
        else None,
    )


class _PageResponse(Protocol):
    @property
    def status_code(self) -> int: ...
    @property
    def text(self) -> str: ...
    def raise_for_status(self) -> None: ...


class _KoboldLiteHandler(ProxyHandlerMixin):
    """set by run_proxy on the per-run subclass."""

    protocol_version = "HTTP/1.1"
    upstream: ClassVar[str] = ""
    assets: ClassVar[dict[str, Path]] = {}
    variant: ClassVar[str] = "local"
    external: ClassVar[tuple[str, str] | None] = None
    sessions: ClassVar[Any] = None
    service: ClassVar[speech_cfg.KoboldcppStartupServiceSettings | None] = None
    audio_service: ClassVar[speech_cfg.AudiocppStartupRequestServiceSettings | None] = None
    speech_base: ClassVar[str | None] = None
    body_reader: ClassVar[Callable[[object], bytes] | None] = None
    relay_fn: ClassVar[Callable[..., None] | None] = None
    sender: ClassVar[Callable[..., None] | None] = None
    getter: ClassVar[Callable[..., Any] | None] = None
    backend: ClassVar[Any | None] = None

    def _send_response(self, status: int, body: bytes, content_type: str) -> None:
        sender = type(self).sender
        send = send_bytes if sender is None else sender
        send(self, status, body, content_type)

    @property
    def engine(self) -> profile_cfg.AsrStartupEngine | None:
        selected = speech_cfg.KOBOLDCPP_SERVICE if self.service is None else self.service
        return selected.transcription_engine

    def _forward(self, method: str) -> None:
        path = urlsplit(self.path).path
        if self.sessions.route(self, method, path, self.engine):
            return
        if method == "GET" and http_api.static_get(self, path, self.engine, "KoboldCpp"):
            return
        if self._local_get(method, path):
            return
        self._relay(method, path)

    def _local_get(self, method: str, path: str) -> bool:
        """Serve the UI, its assets and Lite's own capabilities without touching Kobold."""
        if method != "GET":
            return False
        if path == "/health":
            self._send_response(200, b'{"status":"ok","service":"kobold-lite-streaming"}', "application/json")
            return True
        if path in self.assets:
            self._send_response(200, self.assets[path].read_bytes(), "text/javascript")
            return True
        if path == "/api/extra/version" and transcription.external(self.engine):
            self._forward_version()
            return True
        if path == "/":
            self._serve_page()
            return True
        return False

    def _forward_version(self) -> None:
        headers = build_forward_headers(self.headers, b"")
        hook = type(self).getter
        get = requests.get if hook is None else hook
        try:
            response = get(self.upstream + self.path, headers=headers, timeout=10)
            response.raise_for_status()
        except requests.RequestException as error:
            forward_upstream_error(self, "kobold-lite", error)
            return
        capabilities = response.json()
        if not isinstance(capabilities, dict):
            raise ValueError("Expected a JSON object")
        selected = type(self).backend
        backend = transcription.backend(self.engine) if selected is None else selected
        capabilities["transcribe"] = backend.ready()
        self._send_response(200, json.dumps(capabilities).encode(), "application/json")

    def _fetch_page(self) -> _PageResponse:
        hook = type(self).getter
        get = requests.get if hook is None else hook
        return get(self.upstream + self.path, timeout=10)

    def _send_page(self, status: int, body: bytes, content_type: str) -> None:
        self._send_response(status, body, content_type)

    def _serve_page(self) -> None:
        """the page runs in the client's browser, so loopback would point at the phone.

        a page this build no longer knows is a named
        503, not a dropped connection
        """
        try:
            response = self._fetch_page()
        except (requests.ConnectionError, requests.Timeout):
            self._send_page(503, b"KoboldCpp is not ready yet", "text/plain; charset=utf-8")
            return
        if backend_unavailable(response.status_code):
            self._send_page(503, b"KoboldCpp is not ready yet", "text/plain; charset=utf-8")
            return
        response.raise_for_status()
        seed = self.external
        if seed is not None:
            host = self.headers.get("Host") or "127.0.0.1"
            seed = (f"http://{host}/v1", seed[1])
        try:
            page = patch_lite(response.text, self.variant, seed)
        except ValueError as error:
            print(f"[kobold-lite] {error}", flush=True)
            self._send_page(503, str(error).encode(), "text/plain; charset=utf-8")
            return
        self._send_page(200, page.encode(), "text/html; charset=utf-8")

    def _relay(self, method: str, path: str) -> None:
        """the embedded page posts here even with an OpenAI provider configured.

        the no-model arm answers OpenAI requests from
        llama.cpp, on this same origin
        """
        reader = type(self).body_reader
        read_body = read_request_body if reader is None else reader
        body = read_body(self)
        if method == "POST" and self.external is not None and path in external_bridge.GENERATE_PATHS:
            external_bridge.respond(self, self.external[0], path, body)
            return
        target = f"http://127.0.0.1:{speech_cfg.AUDIOCPP_SERVICE.port}" if path == "/v1/audio/speech" else self.upstream
        if self.external is not None and path.startswith("/v1/") and path != "/v1/audio/speech":
            target = self.external[0].removesuffix("/v1")
        engine = self.engine
        if (
            method == "POST"
            and path in ("/api/extra/transcribe", "/v1/audio/transcriptions")
            and engine is not None
            and transcription.external(engine)
        ):
            http_api.transcribe(self, body, engine, backend=type(self).backend, sender=type(self).sender)
            return
        if path == "/v1/audio/speech":
            prepared = self._speech_target(target, body)
            if prepared is None:
                return
            target, body = prepared
        forward = type(self).relay_fn
        relay = relay_stream if forward is None else forward
        relay(self, method, target + self.path, build_forward_headers(self.headers, body), body, "kobold-lite")

    def _speech_target(self, target: str, body: bytes) -> tuple[str, bytes] | None:
        """Resolve the speech backend and re-encode its request. None means an error was sent."""
        resolved = self.speech_base or speech_server(
            self.engine, service=self.service, audio_service=self.audio_service
        )
        if resolved is None:
            return target, body
        try:
            return resolved, speech.speech_body(body)
        except (ValueError, TypeError) as error:
            send_json_error(self, 400, str(error), "invalid_request_error")
            return None


def _proxy_parts(
    variant: str,
    request_scope: RequestScope | None,
    external: tuple[str, str] | None,
    service: speech_cfg.KoboldcppStartupServiceSettings | None,
    upstream_port: int | None = None,
) -> tuple[speech_cfg.KoboldcppStartupServiceSettings, str, Any, type]:
    selected = speech_cfg.KOBOLDCPP_SERVICE if service is None else service
    port = speech_cfg.KOBOLDCPP_KCPPS_ARGS["port"] if upstream_port is None else upstream_port
    upstream = f"http://127.0.0.1:{port}"
    sessions = live.Sessions(selected.transcription_engine)
    handler = type(
        "Handler",
        (_KoboldLiteHandler,),
        {
            "upstream": upstream,
            "assets": {"/" + asset.name: asset for asset in streaming_assets(variant)},
            "variant": variant,
            "external": external,
            "sessions": sessions,
            "request_scope": request_scope,
            "service": selected,
            "audio_service": None,
            "speech_base": None,
            "body_reader": None,
            "relay_fn": None,
            "backend": None,
            "sender": None,
            "getter": None,
        },
    )
    return selected, upstream, sessions, handler


def start_listener(
    *,
    public_port: int | None = None,
    internal_port: int | None = None,
    variant: str = "local",
    external: tuple[str, str] | None = None,
    quiet: bool = False,
) -> ThreadedServer:
    """Host the cheap Kobold Lite listener in Workbench. native KoboldCpp stays on demand."""
    selected, upstream, sessions, handler = _proxy_parts(
        variant, None, external, speech_cfg.KOBOLDCPP_SERVICE, internal_port
    )
    port = selected.streaming_ui_port if public_port is None else public_port
    return start_proxy(
        ProxyRoute(handler, selected.streaming_ui_host, port, upstream, "kobold-lite"),
        on_stop=sessions.close,
        quiet=quiet,
    )


def run_proxy(
    variant: str = "local",
    request_scope: RequestScope | None = None,
    on_server: Callable[[ThreadingHTTPServer], None] | None = None,
    external: tuple[str, str] | None = None,
    *,
    service: speech_cfg.KoboldcppStartupServiceSettings | None = None,
    serve: Callable[..., Any] | None = None,
    body_reader: Callable[[object], bytes] | None = None,
    relay: Callable[..., None] | None = None,
    backend: Any | None = None,
    sender: Callable[..., None] | None = None,
    getter: Callable[..., Any] | None = None,
    sessions_factory: Callable[..., Any] | None = None,
    upstream_port: int | None = None,
    audio_service: speech_cfg.AudiocppStartupRequestServiceSettings | None = None,
    speech_base: str | None = None,
) -> None:
    selected, upstream, sessions, handler = _proxy_parts(variant, request_scope, external, service, upstream_port)
    if sessions_factory is not None:
        sessions = sessions_factory(selected.transcription_engine)
    for name, value in (
        ("sessions", sessions),
        ("body_reader", body_reader),
        ("relay_fn", relay),
        ("backend", backend),
        ("sender", sender),
        ("getter", getter),
        ("audio_service", audio_service),
        ("speech_base", speech_base),
    ):
        setattr(handler, name, value)
    server = serve_proxy if serve is None else serve
    try:
        server(handler, selected.streaming_ui_host, selected.streaming_ui_port, upstream, "kobold-lite", on_server)
    finally:
        sessions.close()


if __name__ == "__main__":
    main()
