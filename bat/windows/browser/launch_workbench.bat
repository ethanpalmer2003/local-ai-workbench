@echo off
set "RUN_TITLE=AI Workbench"
set "RUN_MODULE=scripts.launchers.workbench"
if /i "%~1"=="--no-browser" goto headless
if "%AI_WORKBENCH_CONSOLE%"=="1" goto run
set "AI_WORKBENCH_CONSOLE=1"
start "AI Workbench" cmd /c call "%~f0" %*
exit /b %ERRORLEVEL%
:headless
set "RUN_NO_PAUSE=1"
if not exist "%~dp0../../../runs/temp" mkdir "%~dp0../../../runs/temp"
call "%~dp0../_run.bat" --host 0.0.0.0 %* >> "%~dp0../../../runs/temp/workbench-autostart.log" 2>&1
exit /b %ERRORLEVEL%
:run
set "RUN_NO_PAUSE=1"
call "%~dp0../_run.bat" --host 0.0.0.0 %*
exit /b %ERRORLEVEL%
