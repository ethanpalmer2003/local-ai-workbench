@echo off
rem Shared batch runner. Callers set RUN_TITLE and RUN_MODULE before calling it. The call path is
rem the current folder from the bat root and the parent folder from a subfolder.
rem It covers the venv path, working directory, title, pause and exit code.
setlocal
if not defined RUN_MODULE (
  echo [FAIL] _run.bat needs RUN_MODULE
  exit /b 2
)
if not defined RUN_TITLE set "RUN_TITLE=%~dp0../.."
rem the shared check covers the root derivation and the message for a copy run outside the checkout
call "%~dp0_root.bat" "%~dp0../.." %~nx0
if errorlevel 1 exit /b 2
title %RUN_TITLE%
set "PYTHONPYCACHEPREFIX=%~dp0../../runs/shared-state/cache/pycache"
if "%RUN_QUERY%"=="1" goto query
".venv/Scripts/python.exe" -m scripts.shared.launch_runner --identity "%RUN_TITLE%" -- %RUN_MODULE% %*
set "RUN_EXIT=%ERRORLEVEL%"
popd
echo.
echo [DONE] %RUN_MODULE% exit code %RUN_EXIT%
if not defined RUN_NO_PAUSE pause
exit /b %RUN_EXIT%
:query
".venv/Scripts/python.exe" -m %RUN_MODULE% %*
set "RUN_EXIT=%ERRORLEVEL%"
popd
exit /b %RUN_EXIT%
