@echo off
set "RUN_TITLE=KoboldCpp Launcher"
set "RUN_MODULE=src.launchers.koboldcpp.kobold"
call "%~dp0../../../scripts/windows/_run.bat" %*
exit /b %ERRORLEVEL%
