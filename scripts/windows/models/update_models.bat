@echo off
rem Install missing catalog models and bring installed ones to their newest release: check versioned
rem families, download the newer file, rewrite references and move old weights to trash. --dry-run previews.
set "RUN_TITLE=Model Updates"
set "RUN_MODULE=src.download.models.update_models"
call "%~dp0../_run.bat" %*
exit /b %ERRORLEVEL%
