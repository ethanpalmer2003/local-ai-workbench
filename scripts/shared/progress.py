"""Progress bars for work loops over a known total: one bar, not one print per item."""

from collections.abc import Iterable

from tqdm import tqdm


def progress[T](items: Iterable[T], label: str) -> Iterable[T]:
    """Wrap a finite work loop in a tqdm bar named `label`.

    A terminal shows the bar. A piped run shows nothing per item, which is the point: the loop's
    own output (subprocess logs, result lines) still prints, but announcing every item is the
    bar's job. Result lines stay prints: they carry values, not progress.
    """
    return tqdm(items, desc=label)
