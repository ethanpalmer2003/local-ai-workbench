#!/bin/sh
# Shell mirror of sync_python_env.bat. Keep the uv arguments in parity with it.
# shellcheck disable=SC1091
. "$(dirname "$0")/../_root.sh" "$(dirname "$0")/../../.." "$0"
uv sync --frozen --group dev --exclude-newer "3 days" "$@"
status=$?
if [ "$status" -ne 0 ]; then
  echo "[FAIL] uv sync exited $status"
else
  echo "[OK] .venv matches uv.lock"
fi
exit $status
