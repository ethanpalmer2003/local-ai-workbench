@echo off
rem Resolve and check the checkout root for a batch. Called, never started, so the check and its
rem message live in one place: a copy of any batch run outside the checkout stops here with the
rem folder named, instead of failing somewhere obscure.
rem Leaves the working directory at the root (one pushd, balanced by the caller's popd) and sets
rem REPO_ROOT. Usage: call "<path to this file>" "<candidate root>" %~nx0
pushd "%~1"
if not exist pyproject.toml (
  echo [FAIL] %~2 derived the checkout at "%CD%", which has no pyproject.toml.
  echo [FAIL] Run the batch from the repository, not from a copy placed outside it.
  popd
  exit /b 2
)
set "REPO_ROOT=%CD%"
exit /b 0
