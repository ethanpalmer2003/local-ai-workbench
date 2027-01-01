"""Download catalog models. With no arguments, fetch missing catalog files.

This never looks for newer versions. `update_models` is the one that replaces an older release.
"""

import sys
from collections.abc import Callable

from src.download.models import cli_download, download_catalog
from src.download.models.transfer import DOWNLOAD_SECONDS
from src.shared import consent
from src.shared.platform import terminal

ARBITRARY = {"--repo", "--url", "--file", "--local-dir", "--revision"}


def main(
    argv: list[str] | None = None,
    *,
    catalog_main: Callable[..., int | None] | None = None,
    cli_main: Callable[..., int | None] | None = None,
) -> int:
    """printing usage starts no download, so it answers before the consent question."""
    run_catalog = download_catalog.main if catalog_main is None else catalog_main
    run_cli = cli_download.main if cli_main is None else cli_main
    raw_args = sys.argv[1:] if argv is None else argv
    terminal_flags = {terminal.FLAG, terminal.NO_FLAG}
    given, args = consent.take([arg for arg in raw_args if arg not in terminal_flags])
    if args and ("--help" in args or "-h" in args):
        if ARBITRARY & set(args):
            return run_cli(args) or 0
        return run_catalog(args) or 0
    if not consent.ask("Model download", DOWNLOAD_SECONDS, given):
        return 1
    if args and ARBITRARY & set(args):
        run_cli(consent.forward(given, args))
        return 0
    run_catalog(consent.forward(given, args or ["--download"]))
    return 0


if __name__ == "__main__":
    code = terminal.reexec_in_visible_console(
        "src.download.models.download_models", sys.argv[1:], "Model download", default=True
    )
    if code is not None:
        raise SystemExit(code)
    raise SystemExit(main())
