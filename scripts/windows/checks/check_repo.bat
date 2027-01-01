@echo off
set "RUN_TITLE=Repository Review"
set "RUN_MODULE=src.review"
call "%~dp0../_run.bat" --all --push %*
exit /b %ERRORLEVEL%
