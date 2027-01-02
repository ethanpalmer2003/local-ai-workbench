@echo off
rem Shared batch runner. Callers set RUN_TITLE and RUN_MODULE before calling it. The call path is
rem the current folder from the bat root and the parent folder from a subfolder.
rem It covers the venv path, working directory, title, exit code and the pause that keeps the
rem terminal visible. The local overlay settings batch.pause_always and batch.pause_on_error
rem choose when it waits for Enter. RUN_NO_PAUSE skips the wait.
setlocal
if not defined RUN_MODULE (
  echo [FAIL] _run.bat needs RUN_MODULE
  call :pause_wanted 2
  exit /b 2
)
if not defined RUN_TITLE set "RUN_TITLE=%~dp0../.."
rem the shared check covers the root derivation and the message for a copy run outside the checkout
call "%~dp0_root.bat" "%~dp0../.." %~nx0
if errorlevel 1 goto root_fail
title %RUN_TITLE%
set "PYTHONPYCACHEPREFIX=%~dp0../../runs/shared-state/cache/pycache"
if "%RUN_QUERY%"=="1" goto query
uv run --frozen --group dev python -m src.shared.launch_runner --identity "%RUN_TITLE%" -- %RUN_MODULE% %*
set "RUN_EXIT=%ERRORLEVEL%"
popd
echo.
echo [DONE] %RUN_MODULE% exit code %RUN_EXIT%
call :pause_wanted %RUN_EXIT%
exit /b %RUN_EXIT%
:root_fail
call :pause_wanted 2
exit /b 2
:query
uv run --frozen --group dev python -m %RUN_MODULE% %*
set "RUN_EXIT=%ERRORLEVEL%"
popd
exit /b %RUN_EXIT%
:pause_wanted
if defined RUN_NO_PAUSE exit /b 0
pushd "%~dp0..\.."
"%~dp0..\..\.venv\Scripts\python.exe" -m src.shared.batch_pause --exit %~1
if not errorlevel 1 pause
popd
exit /b 0
