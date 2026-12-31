#!/bin/sh
# Shell mirror of comfyui_bootstrap.bat. Keep the steps and settings in parity with it.
close_on_error() {
  code=$?
  if [ -t 0 ] && [ -t 1 ]; then
    PYTHONPATH="$(dirname "$0")/../../../..${PYTHONPATH:+:$PYTHONPATH}" "$(dirname "$0")/../../../../.venv/bin/python" -m scripts.shared.batch_pause --exit "$code"
    if [ "$?" -eq 0 ]; then
      printf 'Press Enter to close...'
      read -r _ || true
    fi
  fi
  exit "$code"
}
trap close_on_error EXIT
# shellcheck disable=SC1091
. "$(dirname "$0")/../../_root.sh" "$(dirname "$0")/../../../.." "$0"

VENV_PYTHON="$REPO_ROOT/.venv/bin/python"
COMFYUI_ROCM_DIR=$("$VENV_PYTHON" -c "from scripts.config import project_config as p; print(p.COMFYUI_ROCM_DIR)")
COMFYUI_OUTPUT_DIR=$("$VENV_PYTHON" -c "from scripts.config import project_config as p; print(p.OUTPUT_DIR)")
COMFYUI_NODE_FILE=$("$VENV_PYTHON" -c "from scripts.config import sync_configs as s; print(s._installed_node())")
"$VENV_PYTHON" -m scripts.config.sync_configs --only comfyui --apply
if [ $? -ne 0 ]; then
  echo "[FAIL] ComfyUI configuration sync failed. Startup stopped."
  exit 1
fi
if [ -z "$COMFYUI_ROCM_DIR" ]; then
  exit 1
fi
cd "$COMFYUI_ROCM_DIR" || {
  echo "Cannot access $COMFYUI_ROCM_DIR"
  exit 1
}

export PYTHONUTF8=1
# Keep the venv isolated from user-level site-packages that could shadow python_env
export PYTHONNOUSERSITE=1

GREEN=$(printf '\033[32m')
YELLOW=$(printf '\033[33m')
CYAN=$(printf '\033[36m')
RESET=$(printf '\033[0m')

VERSION=unknown
if [ -f .last_update_hash ]; then
  VERSION=$(head -c 10 .last_update_hash)
fi

PYTHON_DIR="$COMFYUI_ROCM_DIR/python_env"
case "$(uname -s)" in
  CYGWIN* | MINGW* | MSYS*)
    VENV_BIN_DIR=Scripts
    PYTHON_BIN="$PYTHON_DIR/python.exe"
    ;;
  *)
    VENV_BIN_DIR=bin
    PYTHON_BIN="$PYTHON_DIR/bin/python"
    ;;
esac
PATH="$PYTHON_DIR:$PYTHON_DIR/$VENV_BIN_DIR:$PATH"
export PATH
if [ ! -f "$PYTHON_BIN" ]; then
  echo "[ERROR] python not found at $PYTHON_BIN"
  exit 1
fi

# ------------------------- installed node contract ---------------------------
if [ -z "$COMFYUI_NODE_FILE" ]; then
  echo "[FAIL] Could not resolve the installed ComfyUI node path. Startup stopped."
  exit 1
fi
printf '%s\n' "${GREEN}[INFO]${RESET} Checking the installed ComfyUI node..."
if ! "$PYTHON_BIN" "$REPO_ROOT/scripts/config/comfyui/verify_node.py" "$COMFYUI_NODE_FILE"; then
  echo "[FAIL] The installed ComfyUI node does not load under this interpreter. Startup stopped."
  exit 1
fi

printf '%s\n' "${GREEN}[INFO]${RESET} Initializing rocm-sdk..."
if ! "$PYTHON_BIN" -m rocm_sdk init >/dev/null 2>&1; then
  printf '%s\n' "${YELLOW}[WARN]${RESET} rocm-sdk init failed. ROCm may not be set up correctly."
fi

HIP_PATH=$("$PYTHON_BIN" -m rocm_sdk path --root)
ROCM_PATH=$HIP_PATH
export HIP_PATH ROCM_PATH

# ------------------------- detect GPU architecture -------------------------
printf '%s\n' "${GREEN}[INFO]${RESET} Detecting GPU architecture..."
GPU_ARCH=$("$PYTHON_BIN" "$COMFYUI_ROCM_DIR/detect_gpu.py" 2>/dev/null | head -n 1)
IS_LEGACY_GPU=0
case "$GPU_ARCH" in
  gfx101* | gfx103*) IS_LEGACY_GPU=1 ;;
esac
IS_RDNA4_GPU=0
case "$GPU_ARCH" in
  gfx120*) IS_RDNA4_GPU=1 ;;
esac
if [ -z "$GPU_ARCH" ]; then
  printf '%s\n' "${YELLOW}[WARN]${RESET} Could not detect GPU architecture."
else
  printf '%s\n' "${GREEN}[INFO]${RESET} GPU arch: ${CYAN}$GPU_ARCH${RESET}"
fi

# disable Flash and MemEff SDP backends on RDNA1/2 only
if [ "$IS_LEGACY_GPU" = 1 ]; then
  printf '%s\n' "${GREEN}[INFO]${RESET} Legacy GPU detected - applying RDNA1/2 SDP overrides."
  export TORCH_BACKENDS_CUDA_FLASH_SDP_ENABLED=0
  export TORCH_BACKENDS_CUDA_MEM_EFF_SDP_ENABLED=0
  export TORCH_BACKENDS_CUDA_MATH_SDP_ENABLED=1
else
  export TORCH_ROCM_AOTRITON_ENABLE_EXPERIMENTAL=1
fi

# ------------------------- cache and database paths ------------------------
export PYTORCH_TUNABLEOP_CACHE_DIR="$COMFYUI_ROCM_DIR/tunableop-cache"
export TRITON_CACHE_DIR="$COMFYUI_ROCM_DIR/triton-cache"
mkdir -p "$TRITON_CACHE_DIR" "$PYTORCH_TUNABLEOP_CACHE_DIR"

# Skip MIOpen and ROCBlas paths for gfx1100 (RDNA3) - not present atm
if [ "$GPU_ARCH" != "gfx1100" ]; then
  SITE_PACKAGES=$("$PYTHON_BIN" -c "import sysconfig; print(sysconfig.get_paths()['purelib'])")
  export MIOPEN_SYSTEM_DB_PATH="$SITE_PACKAGES/_rocm_sdk_devel/bin"
  export ROCBLAS_TENSILE_DB_PATH="$SITE_PACKAGES/_rocm_sdk_devel/bin/rocblas"
  export ROCBLAS_TENSILE_LIBPATH="$SITE_PACKAGES/_rocm_sdk_devel/bin/rocblas/library"
fi

# ------------------------- advanced settings -------------------------------
export COMFYUI_ENABLE_MIOPEN=0
export FLASH_ATTENTION_TRITON_AMD_ENABLE=TRUE
if [ "${FA_AUTOTUNE:-}" = "1" ]; then
  export FLASH_ATTENTION_TRITON_AMD_AUTOTUNE=TRUE
elif [ "${FA_AUTOTUNE:-}" = "0" ]; then
  export FLASH_ATTENTION_TRITON_AMD_AUTOTUNE=FALSE
fi
export MIOPEN_FIND_MODE=2
export MIOPEN_DEBUG_DISABLE_FIND_DB=0
export MIOPEN_ENABLE_LOGGING=0
export TRITON_PRINT_AUTOTUNING=0
export TRITON_CACHE_AUTOTUNING=0

# ------------------------- startup options ---------------------------------
# Variables you can set before calling this script:
#   DISABLE_TRITON=1   DYNAMIC_VRAM=1   SMART_MEMORY=0
#   ATTENTION=flash|sage|pytorch|ck   (ck = comfy-kitchen attention, default on RDNA4)
#   CACHE_MODE=ram|none|lru           (lru = --cache-lru 20)
PARAMS="--disable-partner-nodes --disable-pinned-memory --enable-manager --enable-manager-legacy-ui --output-directory \"$COMFYUI_OUTPUT_DIR\""
if [ "${DISABLE_TRITON:-}" = "1" ]; then
  PARAMS="$PARAMS --disable-triton-backend"
elif [ "${DISABLE_TRITON:-}" = "0" ]; then
  PARAMS="$PARAMS --enable-triton-backend"
fi
if [ "${DYNAMIC_VRAM:-}" = "1" ]; then
  PARAMS="$PARAMS --enable-dynamic-vram"
elif [ "${DYNAMIC_VRAM:-}" = "0" ]; then
  PARAMS="$PARAMS --disable-dynamic-vram"
fi

# RDNA4 defaults to ck-attention unless you picked another attention mode
if [ "$IS_RDNA4_GPU" = 1 ] && [ -z "${ATTENTION:-}" ]; then
  ATTENTION=ck
fi
case "${ATTENTION:-}" in
  flash) PARAMS="$PARAMS --use-flash-attention" ;;
  sage) PARAMS="$PARAMS --use-sage-attention" ;;
  pytorch) PARAMS="$PARAMS --use-pytorch-cross-attention" ;;
  ck) PARAMS="$PARAMS --use-ck-attention" ;;
esac
case "${CACHE_MODE:-}" in
  ram) PARAMS="$PARAMS --cache-ram" ;;
  none) PARAMS="$PARAMS --cache-none" ;;
  lru) PARAMS="$PARAMS --cache-lru 20" ;;
esac
if [ "${SMART_MEMORY:-}" = "0" ]; then
  PARAMS="$PARAMS --disable-smart-memory"
fi

# quad-cross is better for older generation GPUs
if [ "$IS_LEGACY_GPU" = 1 ]; then
  PARAMS="$PARAMS --use-quad-cross-attention"
fi

# ------------------------- keep tracked packages up to date ----------------
printf '%s\n' "${GREEN}[INFO]${RESET} Syncing tracked packages from requirements.txt..."
for pkg in comfyui-frontend-package comfyui-workflow-templates comfyui-embedded-docs comfy-kitchen comfy-aimdo av; do
  wanted=$(grep -i "^$pkg==" "$COMFYUI_ROCM_DIR/requirements.txt" 2>/dev/null | head -n 1 | cut -d= -f3)
  if [ -z "$wanted" ]; then
    continue
  fi
  installed=$("$PYTHON_BIN" -m pip show "$pkg" 2>/dev/null | sed -n 's/^Version: //p' | head -n 1)
  if [ "$installed" != "$wanted" ]; then
    "$PYTHON_BIN" -m pip install "$pkg==$wanted" --quiet 2>/dev/null
    printf '%s\n' "${YELLOW}[UPDATED]${RESET} $pkg $installed > $wanted"
  fi
done

# ------------------------- launch ------------------------------------------
DISPLAY_PARAMS=$(printf '%s' "$PARAMS" | sed 's/--//g')
printf '%s\n' "${GREEN}[INFO]${RESET} [comfyui-rocm] ${CYAN}$VERSION${RESET} starting with: [ ${CYAN}$DISPLAY_PARAMS${RESET} ]"
echo ""
# Intentional word splitting. PARAMS is built as one string, as in the batch mirror.
"$VENV_PYTHON" -m scripts.shared.launch_runner --identity "ComfyUI" -- --exec "$PYTHON_BIN" main.py $PARAMS "$@"
exit $?
