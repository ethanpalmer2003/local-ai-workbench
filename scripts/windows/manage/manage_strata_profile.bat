@echo off
set "RUN_TITLE=Strata Profile Links"
set "RUN_MODULE=src.review.audit.windows.strata_profile"
call "%~dp0../_run.bat" %*
exit /b %ERRORLEVEL%
