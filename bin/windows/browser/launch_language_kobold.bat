@echo off
set "RUN_TITLE=KoboldCpp Language Practice"
set "RUN_MODULE=src.launchers.koboldcpp.kobold"
call "%~dp0../../../scripts/windows/_run.bat" --usage-profile shared --speech-engine audiocpp --practice-ui %*
exit /b %ERRORLEVEL%
