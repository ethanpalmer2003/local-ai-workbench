@echo off
rem Default local coding route.
set "RUN_TITLE=PolyStrata Coding Agent"
set "RUN_MODULE=src.launchers.coding_local"
call "%~dp0../../scripts/windows/_run.bat" %*
exit /b %ERRORLEVEL%
