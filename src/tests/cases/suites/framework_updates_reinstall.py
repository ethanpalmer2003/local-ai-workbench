"""Reinstall-specific framework update tests."""

from pathlib import Path

from src.download.frameworks import framework_catalog as cfg
from src.download.frameworks import update_frameworks as entry
from src.tests.shared.paths import CasePaths


class FrameworkUpdateReinstallMixin:
    def test_reinstall_includes_an_inactive_row(self):

        inactive = cfg.ToolSpec(
            "benchmarks/parked",
            "Parked",
            "frameworks",
            cfg.ReleaseType.BAT,
            "llm/parked",
            in_use=False,
            deferred_reason="parked",
        )
        seen = []

        def process(tool, _folder, check_only, summary=None):
            seen.append((tool.name, tool.in_use, check_only))
            return True

        with CasePaths(__file__).temporary_directory() as folder:
            runtime = entry.UpdateRuntime(
                tools=[inactive],
                process_tool=process,
                toolchain_check=lambda: [],
                prerequisite_check=lambda: [],
                cache_dir=Path(folder) / "cache",
                logs_dir=Path(folder) / "logs",
            )
            self.assertEqual(
                entry.main(["--only", "benchmarks/parked", "--reinstall", "--check-only"], runtime=runtime), 0
            )
        self.assertEqual(seen, [("benchmarks/parked", True, True)])
