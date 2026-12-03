@echo off
rem Land one change: stage, commit with the commit-level gate deferred, and push so the full gate runs once.
rem Flags: -m "message"
set "RUN_TITLE=Land"
set "RUN_MODULE=scripts.tools.land"
call "%~dp0_run.bat" %*
exit /b %ERRORLEVEL%
