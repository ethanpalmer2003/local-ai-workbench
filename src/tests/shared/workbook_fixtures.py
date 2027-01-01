"""In-memory workbook fakes for spreadsheet transcript imports."""

from collections.abc import Iterable
from pathlib import Path
from typing import Any


class FakeWorksheet:
    def __init__(self, rows: Iterable[tuple[Any, ...]], error: Exception | None = None) -> None:
        self.rows = list(rows)
        self.error = error

    def iter_rows(self, values_only: bool = True):
        if not values_only:
            raise AssertionError("transcript import reads values only")
        if self.error is not None:
            raise self.error
        yield from self.rows


class FakeWorkbook:
    def __init__(self, worksheets: Iterable[FakeWorksheet]) -> None:
        self.worksheets = list(worksheets)
        self.closed = False

    def close(self) -> None:
        self.closed = True


class WorkbookLoader:
    def __init__(self, workbook: FakeWorkbook) -> None:
        self.workbook = workbook
        self.calls: list[tuple[Path, bool]] = []

    def __call__(self, path: Path, *, read_only: bool = False) -> FakeWorkbook:
        self.calls.append((path, read_only))
        return self.workbook
