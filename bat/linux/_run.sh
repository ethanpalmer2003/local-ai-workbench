#!/bin/sh
# Shared shell runner. Callers set RUN_TITLE and RUN_MODULE before calling it.
# It covers the venv path, working directory, title, and exit code.
# Unlike _run.bat there is no pause. A terminal running a script stays open
# and a scripted run must never hang waiting for a key.
if [ -z "${RUN_MODULE:-}" ]; then
  echo "[FAIL] _run.sh needs RUN_MODULE"
  exit 2
fi
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
# shellcheck disable=SC1091
. "$SCRIPT_DIR/_root.sh" "$SCRIPT_DIR/../.." "$0"
if [ -t 1 ] && [ -n "${RUN_TITLE:-}" ]; then
  printf '\033]0;%s\007' "$RUN_TITLE"
fi
PYTHONPYCACHEPREFIX="$REPO_ROOT/runs/shared-state/cache/pycache"
export PYTHONPYCACHEPREFIX
# Intentional word splitting. RUN_MODULE may carry arguments, as in _run.bat.
"$REPO_ROOT/.venv/bin/python" -m scripts.shared.launch_runner --identity "${RUN_TITLE:-$RUN_MODULE}" -- $RUN_MODULE "$@"
status=$?
echo ""
echo "[DONE] $RUN_MODULE exit code $status"
exit $status
