@echo off
rem --non-agents keeps coding agents, llama.cpp and Strata running.
rem --yes because the double-click is the confirmation. Pass --non-agents to spare the agent stack.
set "RUN_TITLE=Stop C AI Services"
set "RUN_MODULE=scripts.launchers.kill_all_services"
call "%~dp0../_run.bat" --yes %*
exit /b %ERRORLEVEL%
