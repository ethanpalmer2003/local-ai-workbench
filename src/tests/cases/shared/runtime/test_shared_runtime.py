"""Shared runtime contracts without launching processes or loading model libraries."""

import contextlib
import ctypes
import io
import signal
import socket
import subprocess
import sys
import time
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import psutil

from src.benchmarks.shared.resident_http import ResidentHttp
from src.config.models import api as model_cfg
from src.config.speech.asr.file_profiles import ASR_FILE_PROFILES
from src.launchers.shared.native_abi.cabi import _structures
from src.launchers.shared.native_abi.native_library import LibrarySeams, NativeLibrary
from src.launchers.shared.services import native, process
from src.launchers.shared.transport.multipart import audio_upload
from src.launchers.speech.asr.shared.resident_profiles import build_server_command, profiles
from src.shared import wait
from src.tests.shared import process_fixtures
from src.tests.shared.paths import CasePaths
from src.tests.shared.process_fixtures import exited_process, inspected_process, running_process


class SweepMessageTests(unittest.TestCase):
    def _sweep(self, known):
        from src.shared import processes

        kills: list[int] = []
        with contextlib.redirect_stdout(stream := io.StringIO()):
            processes.sweep_escaped_children(
                5002, 99.0, known, listening=lambda _port: [77], start_time=lambda _pid: 100.0, kill=kills.append
            )
        self.assertEqual(kills, [77])
        return stream.getvalue()

    def test_a_known_descendant_is_reported_as_stopped_not_escaped(self):
        self.assertIn("stopped remaining child", self._sweep({77}))

    def test_a_pid_outside_the_sampled_tree_is_still_reported_as_escaped(self):
        self.assertIn("swept escaped child", self._sweep({88}))

    def test_the_descendant_set_is_sampled_before_the_kill_severs_the_tree(self):
        from src.shared import processes

        events: list[str] = []
        recorded: list[tuple[int, set[int]]] = []

        def descendants(pid: int) -> set[int]:
            events.append(f"sample:{pid}")
            return {5}

        def kill(pid: int, known: set[int], callback, _alive) -> None:
            events.append(f"kill:{pid}")
            recorded.append((pid, known))
            callback()

        def sweep(ports, since, known):
            events.append(f"sweep:{ports}:{since}:{sorted(known)}")
            return []

        processes.kill_process_tree(
            4242, ports=5002, start_time=lambda _pid: 100.0, descendants=descendants, sweep_children=sweep, kill=kill
        )
        self.assertEqual(events, ["sample:4242", "kill:4242", "sweep:5002:100.0:[5]"])
        self.assertEqual(recorded, [(4242, {5})])


class OwnedLaunchTests(unittest.TestCase):
    def _launch(self, bind_job):
        from src.launchers import launch_util

        assigned: list[int] = []
        process = process_fixtures.fake_process(pid=4242)
        with CasePaths(__file__).temporary_directory() as folder:
            hooks = launch_util.LaunchHooks(
                spawn=lambda *_args, **_kwargs: process,
                assign_job=assigned.append,
                prune_temp=lambda: 0,
                temp_dir=Path(folder),
            )
            launch_util.launch_process(["exe"], "title", bind_job=bind_job, hooks=hooks)
        return assigned

    def test_an_owned_launch_joins_the_kill_on_close_job(self):
        self.assertEqual(self._launch(True), [4242])

    def test_a_user_launched_service_is_left_out_of_the_job(self):
        self.assertEqual(self._launch(False), [])


def _posix_ops(getpgid: int):
    from src.shared.platform.linux import processes as linux_processes

    group_kills: list[tuple[int, int]] = []
    pid_kills: list[tuple[int, int]] = []
    ops = linux_processes.PosixOps(
        getpgid=lambda _pid: getpgid,
        killpg=lambda pid, sig: group_kills.append((pid, sig)),
        kill=lambda pid, sig: pid_kills.append((pid, sig)),
    )
    return ops, group_kills, pid_kills


class PosixProcessTests(unittest.TestCase):
    """Linux process-group and launch-option branches tested through the target package."""

    def test_posix_tree_kill_uses_the_group_and_the_sampled_descendants(self):
        from src.shared.platform.linux import processes as linux_processes

        sigkill = getattr(signal, "SIGKILL", 9)
        ops, group_kills, pid_kills = _posix_ops(4242)
        linux_processes.kill_process_tree(4242, {4300}, lambda: None, lambda _: False, ops=ops)
        self.assertEqual(group_kills, [(4242, sigkill)])
        self.assertEqual(pid_kills, [(4300, sigkill), (4242, sigkill)])

    def test_posix_tree_kill_walks_descendants_without_a_group(self):
        from src.shared.platform.linux import processes as linux_processes

        sigkill = getattr(signal, "SIGKILL", 9)
        ops, group_kills, pid_kills = _posix_ops(1)
        linux_processes.kill_process_tree(4242, {4300, 4301}, lambda: None, lambda _: False, ops=ops)
        self.assertEqual(group_kills, [])
        self.assertEqual(pid_kills, [(4301, sigkill), (4300, sigkill), (4242, sigkill)])

    def test_owned_port_kill_refuses_unowned_listeners(self):
        from src.shared import processes

        kills: list[int] = []
        with self.assertRaisesRegex(RuntimeError, "unowned listeners"):
            processes.kill_owned_processes_on_ports(
                [18501],
                owned_pids=set(),
                listening=lambda _port: [4242],
                describe=lambda _pid: "svc",
                kill=lambda pid, **_kwargs: kills.append(pid),
            )
        self.assertEqual(kills, [])

    def test_owned_port_kill_stops_only_owned_pids(self):
        from src.shared import processes

        kills: list[tuple[int, int | None]] = []

        def kill(pid: int, **kwargs: object) -> None:
            ports = kwargs.get("ports")
            kills.append((pid, ports if isinstance(ports, int) else None))

        processes.kill_owned_processes_on_ports([9931], owned_pids={4242}, listening=lambda _port: [4242], kill=kill)
        self.assertEqual(kills, [(4242, 9931)])

    def test_linux_split_launch_starts_a_new_session_and_merge_does_not(self):
        from src.shared.platform.linux import launch as linux_launch

        for merge, expected in ((False, True), (True, False)):
            with self.subTest(merge=merge):
                command, options = linux_launch.launch_options(["exe"], "title", None, merge=merge, bound=False)
            self.assertEqual(command, ["exe"])
            self.assertEqual(options.get("start_new_session", False), expected)
            self.assertNotIn("preexec_fn", options)

    def test_linux_bound_launches_die_with_the_launcher_and_independent_ones_do_not(self):
        from src.shared.platform.linux import launch as linux_launch

        for merge, bound, expected in ((False, True, True), (True, True, True), (False, False, False)):
            with self.subTest(merge=merge, bound=bound):
                _, options = linux_launch.launch_options(["exe"], "title", None, merge=merge, bound=bound)
            if expected:
                self.assertIs(options.get("preexec_fn"), linux_launch._set_parent_death_signal)
            else:
                self.assertNotIn("preexec_fn", options)

    def test_the_parent_death_signal_is_a_noop_without_libc(self):
        from src.shared.platform.linux import launch as linux_launch

        linux_launch._parent_death_signal(None)

    def test_linux_freehand_service_uses_a_transient_systemd_unit(self):
        from src.shared.platform.linux import launch as linux_launch

        calls: list[list[str]] = []

        def fake_run(command, **_kwargs):
            calls.append(list(command))
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with mock.patch("src.shared.platform.linux.launch.subprocess.run", side_effect=fake_run):
            linux_launch.start_freehand_web(
                Path("/cli"),
                env={"FREEHAND_HOME": "freehand-home", "PATH": "/bin"},
                cwd="/repo",
                log_path=Path("freehand-home/web.log"),
            )
        self.assertEqual(calls[0][:3], ["systemctl", "--user", "stop"])
        command = calls[1]
        self.assertEqual(command[:2], ["systemd-run", "--user"])
        self.assertIn("ai-workbench-freehand-web", command)
        self.assertIn("--collect", command)
        self.assertIn("--property=Type=simple", command)
        self.assertIn("--property=WorkingDirectory=/repo", command)
        self.assertIn("--property=StandardOutput=append:freehand-home/web.log", command)
        self.assertIn("--setenv", command)
        self.assertIn("FREEHAND_HOME=freehand-home", command)
        self.assertEqual(command[-3:], ["/cli", "web", "--daemon"])

    def test_linux_listening_pids_reads_psutil_connections(self):
        from src.shared.platform.linux import processes as linux_processes

        connections = [
            SimpleNamespace(
                pid=4242, type=socket.SOCK_STREAM, status=psutil.CONN_LISTEN, laddr=SimpleNamespace(port=9931)
            ),
            SimpleNamespace(pid=4300, type=socket.SOCK_STREAM, status="ESTABLISHED", laddr=SimpleNamespace(port=9931)),
            SimpleNamespace(
                pid=None, type=socket.SOCK_STREAM, status=psutil.CONN_LISTEN, laddr=SimpleNamespace(port=9931)
            ),
            SimpleNamespace(
                pid=4400, type=socket.SOCK_DGRAM, status=psutil.CONN_NONE, laddr=SimpleNamespace(port=9931)
            ),
        ]
        fake_psutil = SimpleNamespace(net_connections=lambda **_kwargs: connections, CONN_LISTEN=psutil.CONN_LISTEN)
        self.assertEqual(linux_processes.listening_pids({"9931"}, process_lib=fake_psutil), [("9931", "4242")])


class ExitReportTests(unittest.TestCase):
    def test_a_normal_code_is_reported_as_itself(self):
        from src.launchers import launch_util

        self.assertEqual(launch_util.describe_exit(0), "0")
        self.assertEqual(launch_util.describe_exit(1), "1")

    def test_a_crash_status_is_reported_with_its_name(self):
        """the value Windows returns for an access violation, which is what a silent death leaves."""
        from src.launchers import launch_util

        self.assertEqual(launch_util.describe_exit(0xC0000005), "0xC0000005 (3221225477, access violation)")
        self.assertEqual(launch_util.describe_exit(0xC0000006), "0xC0000006 (3221225478)")

    def test_teardown_reports_a_process_that_had_already_died(self):
        from src.launchers import launch_util

        process = process_fixtures.fake_process(pid=4242)
        process.returncode = 0xC0000005
        kills: list[int] = []
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = launch_util.stop_process(process, "llama.cpp server", kill=kills.append)
        self.assertEqual(code, 0xC0000005)
        self.assertEqual(kills, [])
        self.assertIn("already exited: 0xC0000005", output.getvalue())

    def test_teardown_reports_a_process_it_had_to_stop(self):
        """a status that came from our own kill must never read like a crash."""
        from src.launchers import launch_util

        process = process_fixtures.fake_process(pid=4242)
        kills: list[int] = []
        with contextlib.redirect_stdout(io.StringIO()) as output:
            launch_util.stop_process(process, "llama.cpp server", kill=kills.append)
        self.assertEqual(kills, [4242])
        self.assertIn("stopped by this run", output.getvalue())

    def test_an_interrupt_stops_through_the_shared_cleanup(self):
        from src.launchers import launch_util

        process = process_fixtures.fake_process(pid=4242)
        process.wait.side_effect = KeyboardInterrupt
        process.terminate.side_effect = AssertionError("direct terminate must not run")
        stops: list[tuple[object, str, bool]] = []

        def stop(item: object, title: str, *, graceful: bool) -> None:
            stops.append((item, title, graceful))

        launch_util._wait_for_exit(process, stop=stop)
        self.assertEqual(stops, [(process, "launcher", True)])

    def test_stop_process_kills_live_descendants(self):
        """the one real-process test in this file: descendant cleanup is the behavior under test.

          and a mock tree cannot prove a grandchild actually died.
        the scope covers stop_process too: its tree kill spawns a real subprocess
        """
        from src.launchers import launch_util
        from src.tests.shared.model_free import fixture_processes

        child_code = "import time; time.sleep(60)"
        parent_code = (
            "import subprocess, sys, time\n"
            f"child = subprocess.Popen([sys.executable, '-c', {child_code!r}])\n"
            "print(child.pid, flush=True)\n"
            "time.sleep(60)\n"
        )
        with fixture_processes():
            parent = subprocess.Popen([sys.executable, "-c", parent_code], stdout=subprocess.PIPE, text=True)
            try:
                assert parent.stdout is not None
                child_pid = int(parent.stdout.readline().strip())
                with contextlib.redirect_stdout(io.StringIO()):
                    launch_util.stop_process(parent, "parent", timeout=10)
                deadline = time.monotonic() + 10
                while psutil.pid_exists(child_pid) and time.monotonic() < deadline:
                    time.sleep(0.1)
                self.assertFalse(psutil.pid_exists(child_pid))
            finally:
                if parent.poll() is None:
                    parent.kill()


class ReadinessRouteTests(unittest.TestCase):
    def test_kobold_ports_are_probed_on_a_route_kobold_serves(self):
        from src.config import launcher_speech as speech_cfg
        from src.shared import processes

        self.assertEqual(processes.backend_for_port(speech_cfg.KOBOLDCPP_PORT), "koboldcpp")
        self.assertEqual(processes.backend_for_port(speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_port), "koboldcpp")
        self.assertEqual(processes.ready_url("koboldcpp", 5002), "http://127.0.0.1:5002/api/v1/model")

    def test_other_ports_keep_the_llama_cpp_and_sd_cpp_routes(self):
        from src.config import launcher_base as base_cfg
        from src.shared import processes

        self.assertEqual(processes.backend_for_port(base_cfg.SDCPP_SERVICE.port), "sdcpp")
        self.assertEqual(processes.backend_for_port(base_cfg.LLAMACPP_SERVICE.port), "llamacpp")


class SharedRuntimeTests(unittest.TestCase):
    def test_python_redirector_resolves_only_its_owned_module_worker(self):
        child = inspected_process(pid=11, parent=10, command=["python", "-m", "owned.module"])
        root = inspected_process(pid=10, parent=1, command=["python", "-m", "owned.module"], children=[child])
        parent = running_process(pid=10)
        worker = process.owned_module_worker(parent, "owned.module", process_factory=lambda _pid: root)
        self.assertEqual(worker.pid, 11)
        self.assertIsNone(worker.poll())
        with self.assertRaisesRegex(RuntimeError, "Cannot identify"):
            process.owned_module_worker(parent, "unrelated.module", process_factory=lambda _pid: root)

    def test_readiness_rejects_dead_process_even_if_probe_is_stale(self):
        worker = exited_process(exit_code=4)
        probes: list[bool] = []
        with self.assertRaisesRegex(RuntimeError, "exited"):
            wait.wait_ready(lambda: probes.append(True) or True, 1, label="fixture", process=worker)
        self.assertEqual(probes, [])

    def test_readiness_deadline_is_bounded_without_real_sleep(self):
        worker = running_process()
        clock = iter([0.0, 0.0, 2.0])
        sleeps: list[float] = []
        with self.assertRaises(TimeoutError):
            wait.wait_ready(
                lambda: False, 1, label="fixture", process=worker, sleep=sleeps.append, monotonic=lambda: next(clock)
            )
        self.assertEqual(sleeps, [0.2])

    def test_readiness_heartbeat_reports_elapsed_against_the_budget(self):
        clock = iter([0.0, 0.0, 11.0, 25.0])
        with contextlib.redirect_stdout(stream := io.StringIO()), self.assertRaises(TimeoutError):
            wait.wait_ready(
                lambda: False,
                20,
                label="Strata",
                process=None,
                interval=1,
                heartbeat_seconds=10,
                sleep=lambda _seconds: None,
                monotonic=lambda: next(clock),
            )
        self.assertIn("[WAIT] Strata still starting: 11 s of 20 s", stream.getvalue())

    def test_readiness_aborts_with_the_callers_reason(self):
        with self.assertRaisesRegex(RuntimeError, "guard tripped"):
            wait.wait_ready(lambda: False, 5, label="fixture", process=None, fail=lambda: "guard tripped")

    def test_owned_graceful_cleanup_escalates_only_after_timeout(self):
        worker = running_process(pid=12345, wait_timeouts=1)
        events: list[str] = []
        kills: list[int] = []
        worker.terminate.side_effect = lambda: events.append("terminate")
        process.stop_owned(worker, timeout=1, graceful=True, kill=kills.append)
        self.assertEqual(events, ["terminate"])
        self.assertEqual(kills, [12345])

    def test_healthy_mismatched_service_is_never_stopped_or_replaced(self):
        launched: list[tuple[object, ...]] = []
        stopped: list[object] = []
        with self.assertRaisesRegex(RuntimeError, "does not match"):
            native.start_server(
                [],
                [],
                12345,
                "fixture",
                lambda: True,
                lambda: False,
                seams=native.StartupSeams(
                    launch=lambda *args, **kwargs: launched.append((args, kwargs)),
                    stop=lambda *args, **kwargs: stopped.append((args, kwargs)),
                ),
            )
        self.assertEqual(launched, [])
        self.assertEqual(stopped, [])

    def test_spawn_observer_sees_a_process_before_readiness_wait(self):
        worker = running_process(pid=12345)
        observed: list[object] = []
        waits: list[list[object]] = []

        def wait(*_args: object, **_kwargs: object) -> None:
            waits.append(list(observed))

        with native._observe_spawns(observed.append):
            native.start_server(
                ["fixture"],
                [],
                12345,
                "fixture",
                lambda: False,
                lambda: False,
                seams=native.StartupSeams(
                    launch=lambda *_args, **_kwargs: worker,
                    wait=wait,
                    stop=lambda *_args, **_kwargs: None,
                    report=lambda *_args, **_kwargs: None,
                    port_open=lambda _port: False,
                ),
            )
        self.assertEqual(observed, [worker])
        self.assertEqual(waits, [[worker]])

    def test_resident_startup_failure_cleans_owned_process_and_log(self):
        worker = running_process(pid=12345)

        def wait(*_args: object, **_kwargs: object) -> None:
            raise TimeoutError("fixture")

        stops: list[tuple[object, object]] = []

        def stop_process(process: object, **kwargs: object) -> None:
            stops.append((process, kwargs.get("timeout")))

        with CasePaths(__file__).temporary_directory() as folder:
            server = ResidentHttp(
                ["fixture.exe"],
                12345,
                Path(folder) / "server.log",
                model_identity="fixture",
                port_open=lambda _port: False,
                spawn=lambda *_args, **_kwargs: worker,
                wait=wait,
                assign_job=lambda _pid: None,
                stop_process=stop_process,
            )
            with self.assertRaises(TimeoutError), server.lifecycle as timer:
                timer.prepare(server.start, combined=True)
            self.assertEqual(len(stops), 1)
            self.assertIs(stops[0][0], worker)
            self.assertEqual(stops[0][1], 10)
            self.assertTrue(server.stream is not None and server.stream.closed)

    def test_server_commands_use_catalog_model_and_requested_port(self):
        for name, profile in ASR_FILE_PROFILES.items():
            if profile.server_arguments is None:
                continue
            command = build_server_command(name, 19123)
            self.assertEqual(command[0], str(profile.server_executable or profile.executable))
            if profile.audio_family:
                from src.launchers.speech.asr.shared.resident_profiles import audio_config

                self.assertEqual(audio_config(name)["models"][0]["path"], str(model_cfg.path(profile.models[0])))
                self.assertIn("{config}", command)
            else:
                self.assertIn(str(model_cfg.path(profile.models[0])), command)
            self.assertEqual(command[command.index("--port") + 1], "19123")
        for _name, (command, _) in profiles(
            19123, qwen_command=lambda: ["qwen", "--port", "0"], cohere_command=lambda: ["cohere", "--port", "0"]
        ).items():
            self.assertEqual(command[command.index("--port") + 1], "19123")

    def test_multipart_binary_roundtrip_uses_independent_mime_parser(self):
        audio = b"\x00\xff\r\nRIFF\x80"
        body, kind = audio_upload(audio, {"language": "fr", "model": "fixture"})
        message = BytesParser(policy=policy.default).parsebytes(f"Content-Type: {kind}\r\n\r\n".encode() + body)
        fields = {
            part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
            for part in message.iter_parts()
        }
        self.assertEqual(fields, {"file": audio, "language": b"fr", "model": b"fixture"})
        with self.assertRaises(ValueError):
            audio_upload(audio, {}, filename='bad"name.wav')

    def test_library_load_failure_closes_dll_search_paths(self):
        events: list[str] = []

        class Directory:
            def __enter__(self):
                events.append("enter")
                return self

            def __exit__(self, *_exc_info):
                events.append("exit")

        def fail_load(_path: str) -> object:
            raise OSError("fixture")

        with self.assertRaises(OSError):
            NativeLibrary(
                Path("fixture.dll"),
                search_dirs=(Path("fixture"),),
                seams=LibrarySeams(add_dll_directory=lambda _path: Directory(), load=fail_load),
            )
        self.assertEqual(events, ["enter", "exit"])

    def test_abi_reader_rejects_unsupported_fields_before_binding(self):
        with self.assertRaisesRegex(ValueError, "Unsupported installed C ABI"):
            _structures("typedef struct Config { double unknown; } Config;", lambda _: True)
        types = _structures("typedef struct Config { int32_t count; float scale; } Config;", lambda _: True)
        self.assertEqual(ctypes.sizeof(types["Config"]), 8)

    def test_library_binding_sets_namespace_and_signature_without_loading_a_dll(self):
        symbol = SimpleNamespace(argtypes=None, restype=None)
        dll = SimpleNamespace(TestCreate=symbol)
        library = NativeLibrary(Path("fixture.dll"), prefix="Test", seams=LibrarySeams(load=lambda _path: dll))
        self.assertIs(library.bind("Create", [ctypes.c_int32], ctypes.c_void_p), symbol)
        self.assertEqual(symbol.argtypes, [ctypes.c_int32])
        self.assertIs(symbol.restype, ctypes.c_void_p)
        library.close()

    def test_shared_audio_conversion_preserves_channel_average_and_duration(self):
        import numpy as np

        from src.launchers.shared.media.audio import decode_audio, mono_resample, pcm_wav

        samples = np.tile(np.array([[0.25, 0.75]], dtype="float32"), (4800, 1))
        mono = mono_resample(samples, 48000)
        decoded, rate = decode_audio(pcm_wav(mono))
        self.assertEqual((rate, decoded.shape), (16000, (1600, 1)))
        self.assertAlmostEqual(float(decoded[800, 0]), 0.5, places=3)


if __name__ == "__main__":
    unittest.main()
