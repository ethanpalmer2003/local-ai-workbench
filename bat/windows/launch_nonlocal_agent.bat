@echo off
rem Nonlocal harness launcher over the configured provider and model.
rem Examples:
rem   launch_nonlocal_agent.bat --harness goose
rem   launch_nonlocal_agent.bat --harness codex
rem   launch_nonlocal_agent.bat --harness opencode
rem   launch_nonlocal_agent.bat --harness freehand

set "RUN_TITLE=Nonlocal Coding Agent"
set "RUN_MODULE=scripts.launchers.coding_agent.nonlocal_agent"
call "%~dp0_run.bat" %*
exit /b %ERRORLEVEL%
