@echo off
set "RUN_TITLE=AI Workbench"
set "RUN_MODULE=scripts.launchers.workbench"
if "%AI_WORKBENCH_CONSOLE%"=="1" goto run
set "AI_WORKBENCH_CONSOLE=1"
start "AI Workbench" cmd /c call "%~f0" %*
exit /b %ERRORLEVEL%
:run
set "RUN_NO_PAUSE=1"
call "%~dp0../_run.bat" --host 0.0.0.0 %*
exit /b %ERRORLEVEL%
