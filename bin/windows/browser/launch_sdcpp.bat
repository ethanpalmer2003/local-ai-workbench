@echo off
set "RUN_TITLE=SdCpp Browser UI"
set "RUN_MODULE=src.launchers.sdcpp.proxy"
call "%~dp0../../../scripts/windows/_run.bat" --open-test %*
exit /b %ERRORLEVEL%
