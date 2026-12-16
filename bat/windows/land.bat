@echo off
rem Land one change: stage, commit through the scoped hooks, and push.
rem Flags: -m "message"
set "RUN_TITLE=Land"
set "RUN_MODULE=scripts.tools.land"
call "%~dp0_run.bat" %*
exit /b %ERRORLEVEL%
