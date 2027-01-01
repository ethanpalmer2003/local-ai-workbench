@echo off
rem Thin wrapper - all logic lives in the Python module.
rem Any override goes through %* below - no need to edit this file.
rem Examples:
rem   launch_llamacpp_pi_agent.bat --ini-profile qwen4
rem   launch_llamacpp_pi_agent.bat --ini-profile glimmer
rem   launch_llamacpp_pi_agent.bat --ini-set ctx-size=131072
rem   launch_llamacpp_pi_agent.bat --ini-skip --ini-set ctx-size=131072
rem - Default agent is Oppi. Choose another with --client pi|oppi|none.
set "RUN_TITLE=Pi"
set "RUN_MODULE=src.launchers.llamacpp.llamacpp_pi"
call "%~dp0../../scripts/windows/_run.bat" %*
exit /b %ERRORLEVEL%
