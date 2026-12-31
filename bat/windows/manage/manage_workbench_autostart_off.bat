@echo off
rem Remove the logon autostart registered by manage_workbench_autostart.
set "RUN_TITLE=Workbench Autostart Off"
set "RUN_MODULE=scripts.tools.maintenance.workbench_autostart"
call "%~dp0../_run.bat" --off %*
exit /b %ERRORLEVEL%
