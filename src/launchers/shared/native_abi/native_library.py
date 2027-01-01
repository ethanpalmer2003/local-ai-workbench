"""Owned native-library search paths and typed symbol binding. Loading is explicit."""

import ctypes
import os
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class LibrarySeams:
    add_dll_directory: Callable[[str], Any] | None = None
    load: Callable[[str], Any] | None = None


class NativeLibrary:
    def __init__(
        self, path: Path, search_dirs: tuple[Path, ...] = (), prefix: str = "", *, seams: LibrarySeams | None = None
    ) -> None:
        active = LibrarySeams() if seams is None else seams
        add_directory = active.add_dll_directory
        if add_directory is None:
            add_directory = getattr(os, "add_dll_directory", None)
        load = ctypes.CDLL if active.load is None else active.load
        self.resources = ExitStack()
        self.prefix = prefix
        try:
            for directory in search_dirs:
                if add_directory is not None:
                    self.resources.enter_context(add_directory(str(directory)))
            self.dll = load(str(path))
        except BaseException:
            self.close()
            raise

    def bind(self, name: str, arguments: list[object], result: object) -> Callable[..., Any]:
        try:
            function = getattr(self.dll, self.prefix + name)
            function.argtypes, function.restype = arguments, result
            return function
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        self.resources.close()
