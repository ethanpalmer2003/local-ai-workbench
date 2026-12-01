@echo off
setlocal
pushd "%~dp0..\.."
if not exist pyproject.toml (
    echo [FAIL] %~nx0 derived the checkout at "%CD%", which has no pyproject.toml.
    popd
    exit /b 2
)
title Sync Python Environment
uv sync --frozen --group dev %*
set "SYNC_EXIT=%ERRORLEVEL%"
popd
if not "%SYNC_EXIT%"=="0" (
    echo [FAIL] uv sync exited %SYNC_EXIT%
) else (
    echo [OK] .venv matches uv.lock
)
pause
exit /b %SYNC_EXIT%
