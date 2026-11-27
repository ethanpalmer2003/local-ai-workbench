@echo off
rem - Prunes orphaned temp extractions, aborted downloads and old logs. --dry-run to preview.

set "RUN_TITLE=Cleanup State"
set "RUN_MODULE=scripts.tools.maintenance.state_cleanup"
call "%~dp0..\_run.bat" %*
exit /b %ERRORLEVEL%
