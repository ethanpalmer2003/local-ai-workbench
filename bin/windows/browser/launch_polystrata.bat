@echo off
rem Launch the PolyStrata Qwen4 lazy proxy and backend terminal.
set "RUN_TITLE=PolyStrata"
set "RUN_MODULE=src.launchers.polystrata_proxy"
call "%~dp0../../../scripts/windows/_run.bat" %*
exit /b %ERRORLEVEL%
