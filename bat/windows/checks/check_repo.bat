@echo off
set "RUN_TITLE=Repository Review"
set "RUN_MODULE=scripts.review"
call "%~dp0../_run.bat" --all --push %*
exit /b %ERRORLEVEL%
