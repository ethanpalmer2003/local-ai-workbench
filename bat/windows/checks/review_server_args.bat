@echo off
rem One llama.cpp profile's effective server command, layer by layer: profile name, optional --build.
set "RUN_TITLE=Llama Server Args"
set "RUN_MODULE=scripts.launchers.llamacpp.server_args"
call "%~dp0../_run.bat" %*
exit /b %ERRORLEVEL%
