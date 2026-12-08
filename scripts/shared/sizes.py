"""One human-readable size format, so two diagnostics cannot drift apart."""


def human_size(value: int) -> str:
    """Bytes as a short unit string, with a dash for nothing measured."""
    if value <= 0:
        return "-"
    scaled = float(value)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if scaled < 1024 or unit == "GiB":
            return f"{scaled:.1f} {unit}" if unit != "B" else f"{value} B"
        scaled /= 1024.0
    return f"{scaled:.1f} GiB"
