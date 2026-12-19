#!/bin/sh
# Shell mirror of manage_rocm_installs.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="ROCm Inventory"
RUN_MODULE="scripts.review.audit.windows.rocm_inventory"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
