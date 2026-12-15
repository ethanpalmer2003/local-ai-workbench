"""Brief Ming Audio Tiny page check through the same running proxy used by the HTML page."""

import json
import time
import wave

import requests

from scripts.benchmarks.shared import reporting
from scripts.benchmarks.shared.reporting import report_run
from scripts.config import launcher_speech as speech_cfg
from scripts.config.models import api as model_cfg
from scripts.shared.execution_context import require_native_execution
from scripts.tests.shared.paths import CasePaths


def main() -> None:
    """/test/ redirects to the practice workspace when it runs, and falls back to this proxy's own page."""
    context = dict(require_native_execution("Ming test-page smoke"))
    root = f"http://127.0.0.1:{speech_cfg.AUDIOCPP_SERVICE.port}"
    model = speech_cfg.AudiocppModel.MING3_AUDIO.value
    run = CasePaths(__file__).new_run()
    print(f"[OUTPUT] {run.root}", flush=True)
    with report_run(
        run, "Ming test page / complete WAV", "audiocpp", settings={"execution_context": context}
    ) as report:
        practice = requests.get(f"http://127.0.0.1:{speech_cfg.LLAMACPP_PRACTICE.port}/test/", timeout=3)
        for path, expected in (
            ("/test/", 200 if practice.status_code == 200 else 307),
            ("/test/comparison.js", 200),
            ("/launchers/audiocpp/pcm_audio.js", 200),
        ):
            response = requests.get(root + path, timeout=5, allow_redirects=False)
            assert response.status_code == expected, f"{path}: {response.status_code}"
            if response.status_code == 200:
                assert response.content, path
        defaults = requests.get(root + "/proxy/config?model=" + model, timeout=10).json()
        assert any(row["id"] == model and row["installed"] for row in defaults["models"])
        assert defaults["streaming"]["pcm_sample_rate"] == 44100
        assert defaults["streaming_supported"] is False
        assert defaults["instruction_option"] is None
        reporting.record_inputs(report, frameworks=("audiocpp",), models={"tts": model_cfg.path(model)})
        (run.artifacts / "page-defaults.json").write_text(json.dumps(defaults, indent=2), encoding="utf-8")
        speech_cfg.AUDIOCPP_SERVICE.model = model
        speech_cfg.AUDIOCPP_SERVICE.streaming.pcm_sample_rate = 44100
        path = run.artifacts / "ming-complete.wav"
        started = time.perf_counter()
        response = requests.post(
            root + "/v1/audio/speech",
            json={
                "model": model,
                "input": "Good morning.",
                "stream": False,
                "response_format": "wav",
                "options": {"language": "en", "voice_id": "US_James", "seed": 42},
            },
            timeout=45,
        )
        response.raise_for_status()
        elapsed = time.perf_counter() - started
        path.write_bytes(response.content)
        with wave.open(str(path), "rb") as audio:
            assert audio.getframerate() == 44100 and any(audio.readframes(audio.getnframes()))
            seconds = audio.getnframes() / audio.getframerate()
        result = {
            "status": "completed",
            "elapsed_s": elapsed,
            "audio_s": seconds,
            "limits": "One short complete WAV request; browser listening quality not graded.",
        }
        report.results.append(result)
        print(f"[OK] Ming complete WAV: {elapsed:.2f}s, {seconds:.2f}s audio at 44100 Hz", flush=True)


if __name__ == "__main__":
    main()
