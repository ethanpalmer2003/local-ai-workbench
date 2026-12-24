@echo off
setlocal
call "%~dp0../_root.bat" "%~dp0../../.." %~nx0
if errorlevel 1 exit /b 2
title Sync Python Environment
uv sync --frozen --group dev --exclude-newer "3 days" %*
set "SYNC_EXIT=%ERRORLEVEL%"
popd
if not "%SYNC_EXIT%"=="0" (
    echo [FAIL] uv sync exited %SYNC_EXIT%
) else (
    echo [OK] .venv matches uv.lock
)
pause
exit /b %SYNC_EXIT%
