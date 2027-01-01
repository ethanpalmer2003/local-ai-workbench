@echo off
rem Thin wrapper - all logic lives in the Python module.
rem Any override goes through %* below - no need to edit this file.
rem Examples:
rem   launch_llamacpp_agent.bat --ini-profile qwen4
rem   launch_llamacpp_agent.bat --ini-profile glimmer
rem   launch_llamacpp_agent.bat --ini-set ctx-size=131072
rem   launch_llamacpp_agent.bat --ini-skip --ini-set ctx-size=131072
rem - Uses the default coding harness. Pass --client to override.
set "RUN_TITLE=llama.cpp Coding Agent"
set "RUN_MODULE=src.launchers.llamacpp.llamacpp_pi"
call "%~dp0../../scripts/windows/_run.bat" %*
exit /b %ERRORLEVEL%
