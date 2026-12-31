@echo off
rem Register the always-on workbench at logon. It loads no model and starts no service by itself.
rem Linux writes the systemd user unit; Windows registers the logon task.
set "RUN_TITLE=Workbench Autostart"
set "RUN_MODULE=scripts.tools.maintenance.workbench_autostart"
call "%~dp0../_run.bat" %*
exit /b %ERRORLEVEL%
