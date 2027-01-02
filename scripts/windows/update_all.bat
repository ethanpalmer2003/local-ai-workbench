@echo off
rem Master setup and update in one run: Python environment, frameworks, toolchains and host prerequisites,
rem models, benchmark corpora and source builds. Use --dry-run to preview, --only step... or --long-only.
set "RUN_TITLE=Setup and Updates"
set "RUN_MODULE=src.download.update_all"
call "%~dp0_run.bat" --yes %*
exit /b %ERRORLEVEL%
