# Resolve and check the checkout root for a shell entry point.
# Sourced, never executed. Uses ROOT_CANDIDATE and ROOT_CALLER, with arguments as fallback.
# Leaves the caller in the root with REPO_ROOT set. A copy run outside the
# checkout stops here with the folder named instead of failing obscurely.
candidate=${ROOT_CANDIDATE:-${1:-}}
caller=${ROOT_CALLER:-${2:-entry point}}
cd "$candidate" || exit 2
if [ ! -f pyproject.toml ]; then
  echo "[FAIL] $caller derived the checkout at \"$(pwd)\", which has no pyproject.toml."
  echo "[FAIL] Run the entry point from the repository, not from a copy placed outside it."
  exit 2
fi
REPO_ROOT=$(pwd)
export REPO_ROOT
