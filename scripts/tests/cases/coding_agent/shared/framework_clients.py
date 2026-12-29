import subprocess
import unittest
from dataclasses import replace
from pathlib import Path

from scripts.benchmarks.coding_agent.shared import benchmark_agents as benchmark
from scripts.benchmarks.coding_agent.shared.framework_tasks import TASKS
from scripts.config import project_config as project_cfg
from scripts.launchers import coding_clients
from scripts.launchers.llamacpp import llamacpp
from scripts.shared.timing import timed
from scripts.tests.shared.model_free import fixture_processes
from scripts.tests.shared.paths import CasePaths, RunPaths
from scripts.tests.shared.process_fixtures import fake_process


class FrameworkClients(unittest.TestCase):
    def test_hanging_verifier_records_a_failed_grade(self):
        def hanging(*_args: object, **_kwargs: object) -> object:
            raise subprocess.TimeoutExpired("verifier", 30)

        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            log = root / "checks.log"
            self.assertFalse(benchmark._grade(TASKS[0], root, log, runner=hanging))
            self.assertIn("Verifier exceeded", log.read_text(encoding="utf-8"))

    def test_reasoning_effort_comes_from_the_profile_not_a_global(self):
        """the default profile sets its own effort. an ini override replaces it, last value wins."""
        command = llamacpp.LlamaConfig().build_cmd(Path("reasoning-test.log"))
        effort = [command[index + 1] for index, value in enumerate(command) if value == "--reasoning-effort"]
        self.assertEqual(effort, ["low"])
        for overrides, expected in (({"reasoning-effort": "low"}, "low"), ({"reasoning-effort": "high"}, "high")):
            command = llamacpp.LlamaConfig(ini_overrides=overrides).build_cmd(Path("reasoning-test.log"))
            indices = [index for index, value in enumerate(command) if value == "--reasoning-effort"]
            self.assertEqual(command[indices[-1] + 1], expected)
        conf = llamacpp.LlamaConfig(ini_overrides={"reasoning-effort": "low", "reasoning-budget": "1024"})
        command = conf.build_cmd(Path("reasoning-test.log"))
        self.assertEqual(command[command.index("--reasoning-budget") + 1], "1024")
        conf = llamacpp.LlamaConfig(ini_overrides={"reasoning": "off", "reasoning-budget": "0"})
        command = conf.build_cmd(Path("reasoning-test.log"))
        self.assertEqual(command[command.index("--reasoning") + 1], "off")
        self.assertEqual(command[command.index("--reasoning-budget") + 1], "0")
        self.assertFalse(coding_clients.model_provider(conf)["models"][0]["compat"]["supportsReasoningEffort"])

    @fixture_processes()
    def test_verifier_rejects_broken_fixture_and_accepts_real_fix(self):
        if not project_cfg.VENV_PYTHON.is_file():
            self.skipTest("this checkout has no virtual environment")
        solutions = {
            "text_utils.py": "def normalize_spaces(text):\n    return ' '.join(text.split())\n",
            "duration.py": (
                "def parse_duration(text):\n    parts = text.strip().split(':')\n"
                "    if len(parts) > 3 or any(not part.isdecimal() for part in parts):\n        raise ValueError\n"
                "    values = list(map(int, parts))\n"
                "    if len(values) > 1 and values[-1] > 59 or len(values) == 3 and values[1] > 59:\n        raise ValueError\n"
                "    return sum(value * 60 ** index for index, value in enumerate(reversed(values)))\n"
            ),
            "ledger.py": (
                "import csv, io\nfrom decimal import Decimal\n\ndef totals(text):\n    result = {}\n"
                "    for row in csv.DictReader(io.StringIO(text)):\n        key = row['category'].strip()\n"
                "        result[key] = result.get(key, Decimal(0)) + Decimal(row['amount'])\n    return result\n"
            ),
            "report.py": (
                "from ledger import totals\n\ndef render(text):\n"
                "    return '\\n'.join(f'{key}: {value:.2f}' for key, value in sorted(totals(text).items()))\n"
            ),
        }
        for task in TASKS:
            with self.subTest(task=task.name), CasePaths(__file__).temporary_directory() as folder:
                root = Path(folder)
                for name, text in task.files.items():
                    (root / name).write_text(text, encoding="utf-8")
                self.assertFalse(benchmark._grade(task, root, root / "checks.log"))
                for name in task.files:
                    (root / name).write_text(solutions[name], encoding="utf-8")
                self.assertTrue(benchmark._grade(task, root, root / "checks.log"))

    def test_benchmark_timeout_stops_client_tree_and_records_failure(self):
        process = fake_process(pid=1234, exit_code=1, wait_timeouts=1)
        kills: list[int] = []
        spawns: list[tuple[list[str], dict[str, object]]] = []
        with CasePaths(__file__).temporary_directory() as folder:

            def spawn(command: list[str], **kwargs: object) -> object:
                spawns.append((command, kwargs))
                return process

            def kill(pid: int) -> None:
                kills.append(pid)

            task = replace(TASKS[0], files={**TASKS[0].files, "fixture_test.py": "import unittest\n"})
            result = benchmark._run_task(
                "pi",
                task,
                1,
                RunPaths(Path(folder)),
                llamacpp.LlamaConfig(),
                1,
                command_builder=lambda *_args, **_kwargs: (["client"], {"PATH": "original"}),
                process_spawner=spawn,
                killer=kill,
                grader=lambda *_args, **_kwargs: True,
            )
            self.assertEqual(kills, [1234])
            self.assertTrue(result.timed_out)
            self.assertFalse(result.passed)
            self.assertTrue(result.tests_passed)
            self.assertEqual(result.max_turns, 12)
            command, options = spawns[0]
            self.assertIn("--extension", command)
            env = options["env"]
            assert isinstance(env, dict)
            self.assertEqual(env["HARNESS_BENCHMARK_MAX_TURNS"], "12")
            self.assertIn("-m unittest discover", command[-1])
            self.assertIn("reply only Done", command[-1])
            self.assertTrue(env["PATH"].startswith(str(project_cfg.VENV_PYTHON.parent)))


if __name__ == "__main__":
    with timed("coding_agent/shared/framework_clients"):
        unittest.main()
