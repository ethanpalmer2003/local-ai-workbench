@echo off
rem Shared batch runner. Callers set RUN_TITLE and RUN_MODULE before calling it; the call path is
rem the current folder from the bat root and the parent folder from a subfolder.
rem It owns the venv path, working directory, title, pause and exit code.
setlocal
if not defined RUN_MODULE (
  echo [FAIL] _run.bat needs RUN_MODULE
  exit /b 2
)
if not defined RUN_TITLE set "RUN_TITLE=%~dp0.."
rem the checkout root is the parent of this bat folder, whatever the host path is
pushd "%~dp0.."
if not exist pyproject.toml (
  echo [FAIL] %~nx0 derived the checkout at "%CD%", which has no pyproject.toml.
  echo [FAIL] Run it from the repository, not from a copy placed outside it.
  popd
  exit /b 2
)
title %RUN_TITLE%
".venv\Scripts\python.exe" -m %RUN_MODULE% %*
set "RUN_EXIT=%ERRORLEVEL%"
popd
echo.
echo [DONE] %RUN_MODULE% exit code %RUN_EXIT%
pause
exit /b %RUN_EXIT%
