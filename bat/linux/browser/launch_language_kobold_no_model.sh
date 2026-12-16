#!/bin/sh
# Shell mirror of launch_language_kobold_no_model.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="KoboldCpp Language Practice (no model, llama.cpp)"
RUN_MODULE="scripts.launchers.koboldcpp.kobold"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --llm external --usage-profile shared --speech-engine audiocpp --practice-ui "$@"
