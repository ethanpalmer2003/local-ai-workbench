@echo off
rem Nonlocal harness launcher over the configured provider and model.
rem Examples:
rem   launch_nonlocal_agent.bat --harness pi
rem   launch_nonlocal_agent.bat --harness oppi
rem   launch_nonlocal_agent.bat --harness codex
rem   launch_nonlocal_agent.bat --harness freehand
set "RUN_TITLE=Nonlocal Coding Agent"
set "RUN_MODULE=src.launchers.coding_agent.nonlocal_agent"
call "%~dp0../../scripts/windows/_run.bat" %*
exit /b %ERRORLEVEL%
