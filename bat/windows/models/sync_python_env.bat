@echo off
rem Run uv sync with the locked arguments, then report whether .venv matches uv.lock.
set "RUN_TITLE=Sync Python Environment"
set "RUN_MODULE=scripts.tools.maintenance.sync_python_env"
call "%~dp0../_run.bat" %*
exit /b %ERRORLEVEL%
