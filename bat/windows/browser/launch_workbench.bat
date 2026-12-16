@echo off
set "RUN_TITLE=AI Workbench"
set "RUN_MODULE=scripts.launchers.workbench"
call "%~dp0../_run.bat" %*
exit /b %ERRORLEVEL%
