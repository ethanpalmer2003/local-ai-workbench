"""Load audio.cpp and record its model/context/memory report."""

import json

import requests

from scripts.benchmarks.shared.reporting import report_run
from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers.launch_util import (
    backend_running,
    build_cli_args,
    kill_process_tree,
    launch_process,
    wait_for_backend,
)
from scripts.shared.timing import timed
from scripts.tests.shared.paths import CasePaths


def get_json(base: str, path: str) -> object:
    response = requests.get(base + path, timeout=5)
    response.raise_for_status()
    return response.json()


def main() -> None:
    output = CasePaths(__file__).new_run()
    with report_run(output, "speech/both/audiocpp/audiocpp_ctx_probe", "audio-probe"):
        ports = (speech_cfg.AUDIOCPP_SERVICE.internal_port, speech_cfg.AUDIOCPP_SERVICE.port, 18889)
        port = next((port for port in ports if backend_running(port)), 18889)
        base = f"http://127.0.0.1:{port}"
        process = None
        log = output.logs / "server.log"
        try:
            if not backend_running(port):
                command = [
                    str(project_cfg.AUDIOCPP_SERVER_EXE),
                    *build_cli_args({**base_cfg.AUDIOCPP_SERVER_ARGS, "port": port}),
                ]
                process = launch_process(
                    command,
                    "audio.cpp context probe",
                    cwd=str(project_cfg.AUDIOCPP_BIN_DIR),
                    kill_ports=port,
                    mode=base_cfg.ConsoleTerminalLaunchMode.MERGE,
                    log_file=str(log),
                )
                if not wait_for_backend(port, 90, process=process):
                    raise TimeoutError(f"Audio server did not become ready; see {log}")
            before = get_json(base, "/v1/models")
            speech = requests.post(
                base + "/v1/audio/speech",
                json={"model": speech_cfg.AUDIOCPP_SERVICE.model, "input": "hello"},
                timeout=300,
            )
            speech.raise_for_status()
            (output.artifacts / "speech.wav").write_bytes(speech.content)
            report = {"before": before, "after": get_json(base, "/v1/models")}
            (output.artifacts / "models.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            print(json.dumps(report, indent=2))
        finally:
            if process is not None:
                kill_process_tree(process.pid)
                process.wait(timeout=15)
        if log.is_file():
            for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
                if any(
                    word in line.lower() for word in ("ctx", "context", "kv", "buffer", "memory", "vram", "allocated")
                ):
                    print(line)
        print(f"[OUTPUT] {output.root}")


if __name__ == "__main__":
    with timed("speech/both/audiocpp/audiocpp_ctx_probe"):
        main()
