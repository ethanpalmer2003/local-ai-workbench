@echo off
rem Start the workbench on every interface in the configured launch mode: console or headless.
rem Headless starts go through the launch registry and log to runs/temp/workbench-autostart.log.
set "RUN_NO_PAUSE=1"
set "RUN_TITLE=AI Workbench"
set "RUN_MODULE=scripts.launchers.workbench.launch"
call "%~dp0../_run.bat" %*
exit /b %ERRORLEVEL%
