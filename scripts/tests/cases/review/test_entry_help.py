"""A script that can start a service, a download or a benchmark answers --help before it runs.

The census is every `__main__` module under benchmarks, launchers and download. A shim whose only
job is to call a main that covers its parser names that file instead, so the check reads where the
parser really lives.
"""

import unittest
from pathlib import Path

from scripts.config import project_config as project_cfg

ROOTS = ("scripts/benchmarks", "scripts/launchers", "scripts/download")
DELEGATES = {
    "scripts.benchmarks.media_inputs.sdcpp.image_backend_compare": (
        "scripts/benchmarks/media_inputs/sdcpp/sdcpp_backend_compare.py"
    ),
    "scripts.benchmarks.media_inputs.sdcpp.video_backend_compare": (
        "scripts/benchmarks/media_inputs/sdcpp/sdcpp_backend_compare.py"
    ),
    "scripts.download.models.download_models": "scripts/download/models/download_catalog.py",
    "scripts.launchers.llamacpp.llamacpp_littlecoder": "scripts/launchers/llamacpp/llamacpp_coding.py",
    "scripts.launchers.llamacpp.llamacpp_nanocoder": "scripts/launchers/llamacpp/llamacpp_coding.py",
    "scripts.launchers.llamacpp.llamacpp_ohmypi": "scripts/launchers/llamacpp/llamacpp_coding.py",
    "scripts.launchers.llamacpp.llamacpp_pi": "scripts/launchers/llamacpp/llamacpp_coding.py",
    "scripts.launchers.workbench": "scripts/launchers/workbench/server.py",
}
MARKER = 'if __name__ == "__main__":'


def modules() -> dict[str, Path]:
    """Each runnable module under the user-facing trees, by dotted name."""
    found: dict[str, Path] = {}
    for root in ROOTS:
        for path in (project_cfg.BASE_DIR / root).rglob("*.py"):
            if MARKER not in path.read_text(encoding="utf-8"):
                continue
            dotted = path.relative_to(project_cfg.BASE_DIR).with_suffix("").as_posix().replace("/", ".")
            found[dotted.removesuffix(".__main__")] = path
    return found


def parser_file(module: str, path: Path) -> Path:
    return project_cfg.BASE_DIR / DELEGATES[module] if module in DELEGATES else path


class EntryHelpTests(unittest.TestCase):
    def test_every_work_starting_entry_answers_help(self):
        missing = []
        for module, path in modules().items():
            target = parser_file(module, path)
            text = target.read_text(encoding="utf-8") if target.is_file() else ""
            has_parser = "ArgumentParser" in text
            has_parse = "parse_args" in text or "parse_known_args" in text
            if not (has_parser and has_parse):
                missing.append(module)
        self.assertFalse(missing, f"no --help parser: {missing}")

    def test_no_delegate_rule_is_stale(self):
        self.assertFalse(set(DELEGATES) - set(modules()))


if __name__ == "__main__":
    unittest.main()
