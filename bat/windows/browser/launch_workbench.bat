@echo off
set "RUN_TITLE=AI Workbench"
set "RUN_MODULE=scripts.launchers.workbench"
call "%~dp0..\_root.bat" "%~dp0..\..\.." %~nx0
if errorlevel 1 exit /b 2
set "RUN_NO_PAUSE=1"
if "%WORKBENCH_HIDDEN_PARENT%"=="1" goto hidden_parent
call :read_mode
if /i "%WORKBENCH_MODE%"=="headless" goto launch_hidden
call "%~dp0../_run.bat" --host 0.0.0.0 %*
exit /b %ERRORLEVEL%
:hidden_parent
call :read_mode
if /i "%WORKBENCH_MODE%"=="headless" goto headless_run
start "AI Workbench" /wait cmd /c call "%~dp0../_run.bat" --host 0.0.0.0 %*
exit /b %ERRORLEVEL%
:launch_hidden
wscript.exe //B //Nologo "%~dp0launch_workbench_hidden.vbs" "%~f0" %*
exit /b %ERRORLEVEL%
:headless_run
if not exist "%~dp0../../../runs/temp" mkdir "%~dp0../../../runs/temp"
call "%~dp0../_run.bat" --host 0.0.0.0 %* >> "%~dp0../../../runs/temp/workbench-autostart.log" 2>&1
exit /b %ERRORLEVEL%
:read_mode
set "WORKBENCH_MODE="
for /f "usebackq delims=" %%M in (`set "RUN_QUERY=1" ^& call "%~dp0../_run.bat" --launch-mode`) do set "WORKBENCH_MODE=%%M"
if not defined WORKBENCH_MODE set "WORKBENCH_MODE=console"
exit /b 0
