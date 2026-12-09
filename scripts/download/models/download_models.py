"""Download catalog models. With no arguments, fetch only the active files that are missing.

This never looks for newer versions. `update_models` is the one that replaces an older release.
"""

import sys

from scripts.download.models import cli_download, download_catalog
from scripts.download.models.transfer import DOWNLOAD_SECONDS
from scripts.shared import consent

ARBITRARY = {"--repo", "--url", "--file", "--local-dir", "--revision"}


def main(argv: list[str] | None = None) -> int:
    given, args = consent.take(sys.argv[1:] if argv is None else argv)
    if args and ("--help" in args or "-h" in args):
        # - printing usage starts no download, so it answers before the consent question
        if ARBITRARY & set(args):
            return cli_download.main(args) or 0
        return download_catalog.main(args) or 0
    if not consent.ask("Model download", DOWNLOAD_SECONDS, given):
        return 1
    if args and ARBITRARY & set(args):
        cli_download.main(consent.forward(given, args))
        return 0
    download_catalog.main(consent.forward(given, args or ["--active", "--download"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
