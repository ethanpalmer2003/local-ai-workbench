"""Order measured arms across rounds so warm caches and drift do not favor one arm.

Runners that alternate call `measured_order` each round. The default pattern rotates the starting
arm by one position per round: with three arms, rounds run abc, bca, cab. Change the pattern in this
module to change every alternating runner together.
"""

from collections.abc import Iterable


def measured_order[T](items: Iterable[T], round_index: int) -> tuple[T, ...]:
    """The items in measurement order for one zero-based round.

    Rotation swaps two arms every round. An empty input returns an empty tuple.
    """
    values = tuple(items)
    if not values:
        return ()
    offset = round_index % len(values)
    return values[offset:] + values[:offset]
