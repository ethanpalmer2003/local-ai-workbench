"""Line removals that must remove exactly what they claim to remove.

A filter that matches nothing leaves the entry it meant to delete and still reports success. The caller
states the expected count first, from a scan it already trusts, and a mismatch raises before anything is
written, so the removal fails closed instead of silently keeping the line.
"""

from collections.abc import Callable, Iterable


def count_matching(lines: Iterable[str], should_remove: Callable[[str], bool]) -> int:
    """How many lines a removal predicate would take."""
    return sum(1 for line in lines if should_remove(line))


def remove_matching_lines(
    lines: Iterable[str], should_remove: Callable[[str], bool], *, expected_removed: int, label: str = "lines"
) -> tuple[list[str], int]:
    """The kept lines and the removed count, or a refusal when the count disagrees with the expectation."""
    kept: list[str] = []
    removed = 0
    for line in lines:
        if should_remove(line):
            removed += 1
        else:
            kept.append(line)
    if removed != expected_removed:
        raise ValueError(f"{label}: expected to remove {expected_removed} line(s), removed {removed}")
    return kept, removed
