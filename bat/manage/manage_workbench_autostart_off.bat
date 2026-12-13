@echo off
rem Remove the workbench logon task registered by manage_workbench_autostart.bat.
schtasks /delete /f /tn "AI Workbench"
if errorlevel 1 exit /b 1
echo [OK] AI Workbench autostart removed. A running workbench keeps serving until stopped.
