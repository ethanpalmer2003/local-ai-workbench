@echo off
rem Create or sync .venv from uv.lock, install hooks and report whether the environment matches.
set "RUN_TITLE=Sync Python Environment"
set "RUN_MODULE=src.tools.maintenance.sync_python_env"
call "%~dp0../_run.bat" %*
exit /b %ERRORLEVEL%
