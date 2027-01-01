"""Shared GPU memory snapshot and adapter-counter protocol types."""

from dataclasses import dataclass
from typing import Protocol, TypedDict


class GpuProcessUsage(TypedDict):
    """One process's dedicated GPU memory on the selected adapter."""

    pid: int
    used_mb: float
    adapter_id: str | None


class GpuAdapterCounter(Protocol):
    """Context-managed adapter counter exposing raw counter samples."""

    def __enter__(self) -> "GpuAdapterCounter":
        """Enter the counter context."""
        ...

    def __exit__(self, *args: object) -> None:
        """Close the counter context."""
        ...

    def samples(self) -> object:
        """Return the latest raw adapter counter samples."""
        ...


@dataclass(frozen=True)
class GpuMemorySnapshot:
    used_mb: float
    total_mb: float | None
    process_used_mb: float | None
    other_ai_mb: float | None = None
    other_non_ai_mb: float | None = None
    adapter_id: str | None = None
    shared_used_mb: float | None = None

    @property
    def available_mb(self) -> float | None:
        return None if self.total_mb is None else max(self.total_mb - self.used_mb, 0.0)

    @property
    def other_used_mb(self) -> float | None:
        return None if self.process_used_mb is None else max(self.used_mb - self.process_used_mb, 0.0)
