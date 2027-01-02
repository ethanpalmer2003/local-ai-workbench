@echo off
rem Update frameworks, toolchains and host prerequisites only. Use update_all for setup and the full pass.
rem Flags: --skip-comfyui, --check-only, --only name-or-group
rem Runs through the shared progress bar. Every line the updater prints is kept.
rem Double-clicking this batch is the request, so the ten-minute update starts without its prompt.
rem a terminal that cannot answer a prompt would otherwise hold the stage until its cap and kill it.
set "RUN_TITLE=Framework Updates"
set "RUN_MODULE=src.tools.stage_runner"
call "%~dp0_run.bat" src.download.frameworks.update_frameworks --stage-known frameworks --yes %*
exit /b %ERRORLEVEL%
