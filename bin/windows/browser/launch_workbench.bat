@echo off
rem Start the workbench on every interface in the configured launch mode: console or headless.
rem Headless starts go through the launch registry and write the autostart log under the temporary runs tree.
set "RUN_NO_PAUSE=1"
set "RUN_TITLE=AI Workbench"
set "RUN_MODULE=src.launchers.workbench.launch"
call "%~dp0../../../scripts/windows/_run.bat" %*
exit /b %ERRORLEVEL%
