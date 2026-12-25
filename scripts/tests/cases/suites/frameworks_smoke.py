"""Default model-free regressions. `--suite` selects native launcher or backend checks.

at or over this a class total is named at the end of the
suite run as a potential bottleneck
"""

import argparse
import contextlib
import importlib.metadata
import json
import os
import shutil
import sys
import time
import tomllib
import unittest
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import requests

from scripts.benchmarks.shared.reporting import RunReport
from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.speech.both.audiocpp import server as audio_cfg
from scripts.launchers import launch_util
from scripts.launchers.llamacpp import llamacpp, llamacpp_coding
from scripts.launchers.sdcpp import server as sdcpp
from scripts.launchers.speech.both.audiocpp import audiocpp_catalog
from scripts.shared import consent
from scripts.shared.platform import terminal
from scripts.shared.timing import timed
from scripts.shared.wait import http_ready
from scripts.tests.cases.suites import live_frameworks, quick_validation
from scripts.tests.cases.suites.frameworks_launch_commands import LaunchCommands
from scripts.tests.cases.suites.frameworks_smoke_proxy import ProxyHTTP
from scripts.tests.cases.suites.launcher_behaviors import LauncherBehaviors
from scripts.tests.cases.suites.smoke_reporting import _PytestRun, _Tee, run_totals, skipped_lines, slow_classes
from scripts.tests.shared.model_checks import requires_model_check
from scripts.tests.shared.native_suites import SUITES
from scripts.tests.shared.paths import CasePaths, RunPaths


@requires_model_check
class DefaultPaths(unittest.TestCase):
    def test_venv_and_lock(self):
        """the floor comes from pyproject, so bumping the interpreter is one edit and not two."""
        if not project_cfg.VENV_DIR.is_dir():
            self.skipTest("this checkout has no virtual environment")
        self.assertEqual(Path(sys.prefix).resolve(), project_cfg.VENV_DIR.resolve())
        declared = tomllib.loads((project_cfg.BASE_DIR / "pyproject.toml").read_text(encoding="utf-8"))
        floor = declared["project"]["requires-python"].lstrip(">=^~")
        self.assertEqual(sys.version_info[: len(floor.split("."))], tuple(int(part) for part in floor.split(".")))
        lock = tomllib.loads((project_cfg.BASE_DIR / "uv.lock").read_text(encoding="utf-8"))
        for entry in lock.get("package", []):
            name, version = entry.get("name"), entry.get("version")
            if not name or not version:
                continue
            try:
                installed_version = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                continue
            with self.subTest(package=name):
                self.assertEqual(installed_version, version)

    def test_sdcpp_default_files(self):
        for path in (sdcpp.build_dir() / "sd-server.exe", Path(str(base_cfg.SDCPP_SERVER_ARGS["m"]))):
            self.assertTrue(path.is_file(), str(path))
        self.assertTrue(Path(base_cfg.SDCPP_LORA_DIR).is_dir(), base_cfg.SDCPP_LORA_DIR)

    def test_audiocpp_default_files_and_voice(self):
        """a configured default voice must resolve to a clip reference. With none, cloning stays off."""
        self.assertTrue(project_cfg.AUDIOCPP_SERVER_EXE.is_file())
        config = audio_cfg.read(Path(base_cfg.AUDIOCPP_SERVER_ARGS["config"]))
        models = [model for model in config["models"] if model["id"] == speech_cfg.AUDIOCPP_SERVICE.model]
        self.assertEqual(len(models), 1, "default audio model must exist in server.json")
        self.assertTrue(Path(models[0]["path"]).is_file(), models[0]["path"])
        reference = audiocpp_catalog.resolve_voice_ref(speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value)
        if speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value:
            self.assertIsNotNone(reference, "configured default voice has no reference clip")
        else:
            self.assertIsNone(reference)

    def test_llamacpp_coding_default_files(self):
        conf = llamacpp.LlamaConfig()
        for path in (
            conf.exe,
            conf.model,
            conf.ini_path,
            coding_clients.LITTLECODER_CLIENT.entry,
            coding_clients.PI_CLIENT.entry,
        ):
            self.assertTrue(path.is_file(), str(path))
        self.assertIsNotNone(shutil.which(coding_clients.PI_CLIENT.runtime_cmd), "JS runtime missing")
        self.assertTrue(conf.get_ini(), "default INI is empty or unreadable")

    def test_kobold_default_files(self):
        for path in (
            speech_cfg.KOBOLDCPP_SERVICE.exe,
            speech_cfg.KOBOLDCPP_SERVICE.config,
            speech_cfg.kobold_chat_model_path(),
        ):
            self.assertTrue(path.is_file(), str(path))

    def test_dsh_default_files(self):
        for path in (coding_clients.DEEPSEEK_CLIENT.exe, coding_clients.DEEPSEEK_CLIENT.patch_path()):
            self.assertTrue(path.is_file(), str(path))


class DefaultPorts(unittest.TestCase):
    """Port ownership is this repository's config, so it runs without a model check."""

    def test_ports_are_distinct(self):
        ports = [base_cfg.LLAMACPP_SERVICE.port, base_cfg.LLAMACPP_SERVICE.internal_port, live_frameworks.kobold_port()]
        for service in (base_cfg.SDCPP_SERVICE, speech_cfg.AUDIOCPP_SERVICE):
            ports.extend((service.port, service.internal_port))
        self.assertEqual(len(ports), len(set(ports)), "default ports collide")


def answer(status: int) -> requests.Response:
    """A real response object, so raise_for_status behaves as it does against a server."""
    response = requests.Response()
    response.status_code = status
    response.url = "http://backend/health"
    return response


class StateAndReadiness(unittest.TestCase):
    def test_readiness_only_suppresses_expected_backend_unavailability(self):
        def raise_error(error: Exception):
            def fetch(*_args: object, **_kwargs: object) -> requests.Response:
                raise error

            return fetch

        def fetch_status(status: int):
            def fetch(*_args: object, **_kwargs: object) -> requests.Response:
                return answer(status)

            return fetch

        for error in (requests.ConnectionError("refused"), requests.Timeout("slow")):
            getter = raise_error(error)
            with self.subTest(error=error):
                self.assertFalse(http_ready("http://backend/health", strict=True, get=getter))
        for status in (502, 503, 504):
            getter = fetch_status(status)
            with self.subTest(status=status):
                self.assertFalse(http_ready("http://backend/health", strict=True, get=getter))
        for status in (404, 500):
            getter = fetch_status(status)
            with self.subTest(status=status), self.assertRaises(requests.HTTPError):
                http_ready("http://backend/health", strict=True, get=getter)
        reachable = fetch_status(200)
        self.assertTrue(http_ready("http://backend/health", strict=True, get=reachable))

    def test_warmup_unexpected_errors_propagate(self):
        def fail(*_args: object, **_kwargs: object) -> requests.Response:
            raise ValueError("bad request")

        with self.assertRaisesRegex(ValueError, "bad request"):
            launch_util.trigger_preload(
                True, "test", "http://backend/speech", {}, background=False, hooks=launch_util.PreloadHooks(post=fail)
            )

    def test_warmup_waits_for_backend_then_posts_the_payload(self):
        ready_results = iter([False, True])
        ready_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
        seen: list[str] = []
        posted: list[tuple[str, dict[str, object]]] = []
        sleeps: list[float] = []

        def completed() -> None:
            seen.append("done")

        def ready(*args: object, **kwargs: object) -> bool:
            ready_calls.append((args, kwargs))
            return next(ready_results)

        def post(url: str, **kwargs: object) -> requests.Response:
            posted.append((url, kwargs))
            return answer(200)

        launch_util.trigger_preload(
            True,
            "test",
            "http://proxy/speech",
            {"text": "hi"},
            completed,
            background=False,
            ready_url="http://backend/health",
            hooks=launch_util.PreloadHooks(ready=ready, post=post, sleep=sleeps.append),
        )
        self.assertEqual(seen, ["done"])
        self.assertEqual(posted[0][0], "http://proxy/speech")
        self.assertEqual(posted[0][1]["json"], {"text": "hi"})
        self.assertEqual(len(ready_calls), 2)
        self.assertEqual(len(sleeps), 1)

    def test_pi_migration_preserves_local_changes(self):
        with CasePaths(__file__).temporary_directory() as folder:
            old, new = Path(folder) / "old", Path(folder) / "new"
            (old / "sessions").mkdir(parents=True)
            (old / "settings.json").write_text('{"theme":"dark"}', encoding="utf-8")
            (old / "sessions" / "history.jsonl").write_text("history", encoding="utf-8")
            client = replace(coding_clients.PI_CLIENT, agent_dir=new)
            supplied_env = {"PI_CODING_AGENT_DIR": str(old), "LITTLE_CODER_BASH_ALLOW": "custom-command"}
            env = llamacpp_coding.prepare_pi_env(client=client, env=supplied_env)
            self.assertIn("custom-command", env["LITTLE_CODER_BASH_ALLOW"])
            self.assertEqual((new / "sessions" / "history.jsonl").read_text(encoding="utf-8"), "history")
            (new / "settings.json").write_text('{"theme":"light"}', encoding="utf-8")
            llamacpp_coding.prepare_pi_env(client=client, env=supplied_env)
            self.assertEqual(json.loads((new / "settings.json").read_text(encoding="utf-8"))["theme"], "light")
            self.assertEqual(supplied_env["PI_CODING_AGENT_DIR"], str(old))
            for extension in client.extensions:
                self.assertEqual((new / "extensions" / extension.name).read_bytes(), extension.read_bytes())

    def test_health_polling_waits_for_real_success(self):
        probed: list[int] = []
        results = iter([False, False, True])

        def running(port: int) -> bool:
            probed.append(port)
            return next(results)

        self.assertTrue(
            launch_util.wait_for_backend(12345, 1, process=None, interval_s=0, running=running, sleep=lambda _s: None)
        )
        self.assertEqual(probed, [12345, 12345, 12345])
        self.assertFalse(
            launch_util.wait_for_backend(12345, 0, process=None, running=lambda _port: False, sleep=lambda _s: None)
        )


class RunTotals(unittest.TestCase):
    def test_slow_classes_sum_per_test_durations_by_class(self):
        seconds = {
            "tests/test_a.py::Alpha::test_one": 2.4,
            "tests/test_a.py::Alpha::test_two": 2.2,
            "tests/test_b.py::Beta::test_one": 0.5,
            "tests/test_b.py::Gamma::test_one": 5.0,
            "tests/test_b.py::Delta::test_one": 3.0,
        }
        self.assertEqual(slow_classes(seconds), [("Gamma", 5.0), ("Alpha", 4.6)])

    def test_a_clean_run_counts_tests_as_passed_minus_skips(self):
        outcomes = [("passed", "a", ""), ("passed", "b", ""), ("skipped", "c", "reason")]
        self.assertEqual(run_totals(3, 0, outcomes), {"tests": 3, "passed": 2, "skipped": 1, "failed": 0})

    def test_failures_and_errors_both_count_as_failed(self):
        outcomes = [("passed", "a", ""), ("failure", "b", ""), ("error", "c", "")]
        self.assertEqual(run_totals(3, 2, outcomes), {"tests": 3, "passed": 1, "skipped": 0, "failed": 2})

    def test_skipped_lines_group_each_reason_with_its_count_and_categories(self):
        outcomes = [
            ("passed", "a", ""),
            ("skipped", "scripts/tests/cases/shared/models/test_x.py::Case::test_x", "Skipped: reason here"),
            ("skipped", "scripts/tests/cases/suites/frameworks_smoke.py::Case::test_y", "Skipped: other reason"),
            ("skipped", "scripts/tests/cases/suites/frameworks_smoke.py::Case::test_z", "Skipped: reason here"),
        ]
        self.assertEqual(
            skipped_lines(outcomes),
            ["[SUITE] skipped 1 (suites): other reason", "[SUITE] skipped 2 (shared, suites): reason here"],
        )


def _run_native_suite(
    suite: str,
    live_target: str | None,
    probe_names: list[str],
    yes: bool = False,
    *,
    live_runner: Callable[[list[str]], bool] | None = None,
    probe_runner: Callable[[list[str], bool], bool] | None = None,
) -> int:
    names: list[str] = list(live_frameworks.LAUNCHER_TARGETS) if live_target in (None, "all") else [live_target]
    run_live = live_frameworks.run_live if live_runner is None else live_runner
    run_probes = quick_validation.run_probes if probe_runner is None else probe_runner
    title = {"launchers": "Live Launchers", "backends": "Live Backends", "all": "Live All"}[suite]
    previous_title = os.environ.get("AI_TEST_TITLE")
    os.environ["AI_TEST_TITLE"] = title
    launch_util._set_console_title(title)
    try:
        if suite == "backends":
            return 0 if run_probes(probe_names, yes) else 1
        if suite == "launchers":
            return 0 if run_live(names) else 1
        launchers_ok = run_live(names)
        backends_ok = run_probes(probe_names, yes)
        return 0 if launchers_ok and backends_ok else 1
    except RuntimeError as error:
        print(f"[REFUSE] {error}", file=sys.stderr)
        return 2
    finally:
        launch_util._set_console_title(title)
        if previous_title is None:
            os.environ.pop("AI_TEST_TITLE", None)
        else:
            os.environ["AI_TEST_TITLE"] = previous_title


DEFAULT_CLASSES: tuple[type[unittest.TestCase], ...] = (
    DefaultPaths,
    DefaultPorts,
    LaunchCommands,
    StateAndReadiness,
    ProxyHTTP,
    LauncherBehaviors,
    RunTotals,
)


def main(extra_classes: tuple[type[unittest.TestCase], ...] = (), reason: str = "") -> int:
    """the caller's classes are the whole run when it has some. A direct call keeps the default block.

    guard the tests themselves against accidental
    process/port side effects
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=SUITES, help="native suite to run: launcher wiring, backend probes, or both")
    parser.add_argument(
        "--live",
        choices=(*live_frameworks.LAUNCHER_TARGETS, "all"),
        help="launcher target for --suite launchers/all (default: all)",
    )
    parser.add_argument(
        "--only",
        nargs="+",
        choices=tuple(quick_validation.PROBES),
        default=list(quick_validation.PROBES),
        help="probe target for --suite backends/all (default: all)",
    )
    parser.add_argument("--timeout", type=float, default=300, help="live startup/generation timeout in seconds")
    parser.add_argument(
        "--with-regressions", action="store_true", help="run the model-free suite before the native suite"
    )
    parser.add_argument("--ini-set", action="append", default=[], help=argparse.SUPPRESS)
    parser.add_argument("--all", action="store_true", help="run every test class, not just the ones the change reaches")
    parser.add_argument(
        "--verbose", action="store_true", help="print every pytest line, captured logs and skip details"
    )
    parser.add_argument("--worker", choices=live_frameworks.WORKER_TARGETS, help=argparse.SUPPRESS)
    consent.flag(parser)
    args = parser.parse_args()
    live_frameworks.live_timeout = args.timeout
    if args.worker:
        return live_frameworks.worker_main(args.worker, args.ini_set)
    native_suite = args.suite or ("launchers" if args.live else None)
    if native_suite and not args.with_regressions:
        return _run_native_suite(native_suite, args.live, args.only, args.yes)
    classes = extra_classes or DEFAULT_CLASSES
    output = CasePaths(__file__).new_run()
    report = RunReport(
        "default regressions",
        "model-free",
        settings={
            "test_mode": "model_free",
            "checks": ["mocked_unit", "loopback_integration", "local_assets"],
            "reason": reason or "every class",
            "native_suite_after_regressions": native_suite,
        },
    )
    report.save(output)
    log_path = output.logs / f"regression_{time.time_ns()}.log"
    return _run_regressions(classes, output, report, log_path, native_suite, args.live, args.only, args.verbose)


def _node_ids(classes: tuple[type[unittest.TestCase], ...]) -> list[str]:
    """Explicit class selection: unregistered modules must never be collected."""
    ids = []
    for test_class in classes:
        module = sys.modules[test_class.__module__]
        source = Path(str(module.__file__)).as_posix()
        ids.append(f"{source}::{test_class.__qualname__}")
    return ids


def _run_regressions(
    classes: tuple[type[unittest.TestCase], ...],
    output: RunPaths,
    report: RunReport,
    log_path: Path,
    native_suite: str | None,
    live: str | None,
    only: list[str],
    verbose: bool = False,
) -> int:
    """Run the registered classes through pytest, inside the model-free process guards.

    one file states the outcome, so nobody has to re-run the
    suite to read a count that scrolled past
    """
    import pytest

    from scripts.tests.shared.model_free import model_free_boundary

    started = time.perf_counter()
    runner = _PytestRun()
    pytest_args = ["-q"]
    if verbose:
        pytest_args += ["-s", "-rs"]
    pytest_args += ["--no-header", "--tb=short", "-p", "no:cacheprovider", *_node_ids(classes)]
    console_out, console_err = sys.stdout, sys.stderr
    with log_path.open("w", encoding="utf-8") as log:
        tee_out, tee_err = _Tee(console_out, log), _Tee(console_err, log)
        with (
            model_free_boundary(),
            contextlib.redirect_stdout(tee_out),
            contextlib.redirect_stderr(tee_err),
            launch_util._forbid_process_actions(),
        ):
            code = pytest.main(pytest_args, plugins=[runner])
    (output.artifacts / "timings.json").write_text(json.dumps(runner.seconds, indent=2), encoding="utf-8")
    summary_lines: list[str] = []
    for status, test_id, detail in runner.outcomes:
        if status == "passed":
            continue
        summary_lines.append(f"{status.upper()}: {test_id}\n{detail}\n")
        report.results.append(
            {"test": test_id, "status": status, "message": detail.strip().splitlines()[-1] if detail.strip() else ""}
        )
    (output.artifacts / "unittest.txt").write_text("\n".join(summary_lines), encoding="utf-8")
    report.status = "completed" if code == 0 else "failed"
    if code:
        report.error = f"{sum(1 for status, _, _ in runner.outcomes if status == 'failure')} failures, "
        report.error += f"{sum(1 for status, _, _ in runner.outcomes if status == 'error')} errors"
    report.save(output)
    totals = run_totals(runner.collected, runner.failed, runner.outcomes)
    summary = {
        "status": report.status,
        "reason": report.settings.get("reason"),
        "seconds": round(time.perf_counter() - started, 1),
        "test_classes": len(classes),
        **totals,
        "artifacts": str(output.artifacts),
        "failures": str(output.artifacts / "unittest.txt"),
        "log": str(log_path),
    }
    (output.artifacts / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(
        f"[SUITE] {totals['passed']} passed, {totals['skipped']} skipped, {totals['failed']} failed "
        f"in {summary['seconds']} s ({len(classes)} classes)"
    )
    for line in skipped_lines(runner.outcomes):
        print(line)
    slow = slow_classes(runner.seconds)
    if slow and (code or verbose):
        print("[SUITE] slow: " + ", ".join(f"{name} {secs:.1f}s" for name, secs in slow))
    if code or verbose:
        print(f"[OUTPUT] {output.artifacts}")
        print(f"[LOG] regression details: {log_path}")
        print(f"[LOG] failure details: {output.artifacts / 'unittest.txt'}")
    if code:
        return 1
    if native_suite:
        return _run_native_suite(native_suite, live, only)
    print("[NEXT] run bat/windows/checks/test_live_launchers.bat or test_live_backends.bat")
    return 0


if __name__ == "__main__":
    code = terminal.reexec_in_visible_console(
        "scripts.tests.cases.suites.frameworks_smoke", sys.argv[1:], "Framework smoke suite"
    )
    if code is not None:
        raise SystemExit(code)
    sys.argv = [sys.argv[0], *[argument for argument in sys.argv[1:] if argument != terminal.FLAG]]
    with timed("shared/frameworks_smoke"):
        raise SystemExit(main())
