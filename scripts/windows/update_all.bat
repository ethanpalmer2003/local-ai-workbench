@echo off
rem Full routine update in one run: frameworks and toolchains, models, Python environment,
rem benchmark corpora and source builds. Use --long-only for just the last three.
rem Flags: --dry-run, --only step..., --long-only
set "RUN_TITLE=All Updates"
set "RUN_MODULE=src.download.update_all"
call "%~dp0_run.bat" --yes %*
exit /b %ERRORLEVEL%
