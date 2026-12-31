@echo off
rem Register the always-on workbench to launch at logon. It loads no model and starts no
rem service by itself: starting things stays in the page, per service or start-selected.
rem Double-click is the confirmation. Remove it with manage_workbench_autostart_off.bat.
call "%~dp0..\_root.bat" "%~dp0..\..\.." %~nx0
if errorlevel 1 exit /b 2
schtasks /create /f /tn "AI Workbench" /sc onlogon /tr "wscript.exe //B //Nologo \"%~dp0..\browser\launch_workbench_hidden.vbs\" \"%~dp0..\browser\launch_workbench.bat\" --no-browser --host 0.0.0.0"
set "RESULT=%ERRORLEVEL%"
popd
if not "%RESULT%"=="0" exit /b 1
echo [OK] AI Workbench autostart registered for the next logon.
