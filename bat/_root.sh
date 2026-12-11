# Resolve and check the checkout root for a shell entry point.
# Sourced, never executed. Usage: . _root.sh <candidate-root> <caller-name>
# Leaves the caller in the root with REPO_ROOT set. A copy run outside the
# checkout stops here with the folder named instead of failing obscurely.
cd "$1" || exit 2
if [ ! -f pyproject.toml ]; then
  echo "[FAIL] ${2:-entry point} derived the checkout at \"$(pwd)\", which has no pyproject.toml."
  echo "[FAIL] Run the entry point from the repository, not from a copy placed outside it."
  exit 2
fi
REPO_ROOT=$(pwd)
export REPO_ROOT
