#!/bin/sh
# Shell mirror of launch_comfyui.bat. Keep the settings in parity with it.
ATTENTION=sage
CACHE_MODE=none
SMART_MEMORY=0
# Default 0111: SMART_MEMORY / FA_AUTOTUNE / DISABLE_TRITON / DYNAMIC_VRAM.
# Keep smart memory off. The other three settings need isolated benchmark comparisons.
FA_AUTOTUNE=1
DISABLE_TRITON=1
DYNAMIC_VRAM=1
export ATTENTION CACHE_MODE SMART_MEMORY FA_AUTOTUNE DISABLE_TRITON DYNAMIC_VRAM
exec "$(dirname "$0")/comfyui_bootstrap.sh" "$@"
