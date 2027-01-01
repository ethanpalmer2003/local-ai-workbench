@echo off
set "RUN_TITLE=KoboldCpp chat (no model, llama.cpp)"
set "RUN_MODULE=src.launchers.koboldcpp.kobold"
call "%~dp0../../../scripts/windows/_run.bat" --llm external --usage-profile shared %*
exit /b %ERRORLEVEL%
