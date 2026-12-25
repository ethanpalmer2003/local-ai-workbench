@echo off
set "RUN_TITLE=Paseo"
set "RUN_MODULE=scripts.launchers.coding_agent.paseo"
call "%~dp0_run.bat" %*
exit /b %ERRORLEVEL%
