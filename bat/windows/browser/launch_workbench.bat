@echo off
set "RUN_TITLE=AI Workbench"
set "RUN_MODULE=scripts.launchers.workbench"
call "%~dp0../_run.bat" --host 0.0.0.0 %*
exit /b %ERRORLEVEL%
