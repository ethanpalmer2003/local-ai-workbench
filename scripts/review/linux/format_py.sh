#!/bin/sh
# Shell mirror of format_py.bat. Keep the module arguments in parity with it.
# shellcheck disable=SC1091
. "$(dirname "$0")/../../../bat/linux/_root.sh" "$(dirname "$0")/../../.." "$0"
"$REPO_ROOT/.venv/bin/python" -m scripts.review.tools.format_py "$@"
exit $?
