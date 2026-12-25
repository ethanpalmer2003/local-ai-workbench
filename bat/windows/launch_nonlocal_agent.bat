@echo off
rem Nonlocal harness launcher over OpenCode Go DeepSeek V4.1 Flash.
rem Examples:
rem   launch_nonlocal_agent.bat --harness goose
rem   launch_nonlocal_agent.bat --harness codex
rem   launch_nonlocal_agent.bat --harness opencode

set "RUN_TITLE=Nonlocal Coding Agent"
set "RUN_MODULE=scripts.launchers.coding_agent.nonlocal_agent"
call "%~dp0_run.bat" %*
exit /b %ERRORLEVEL%
