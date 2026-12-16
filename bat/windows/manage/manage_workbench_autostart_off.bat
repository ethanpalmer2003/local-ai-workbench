@echo off
rem Remove the workbench logon task registered by manage_workbench_autostart.bat.
call "%~dp0..\_root.bat" "%~dp0..\..\.." %~nx0
if errorlevel 1 exit /b 2
schtasks /delete /f /tn "AI Workbench"
set "RESULT=%ERRORLEVEL%"
popd
if not "%RESULT%"=="0" exit /b 1
echo [OK] AI Workbench autostart removed. A running workbench keeps serving until stopped.
