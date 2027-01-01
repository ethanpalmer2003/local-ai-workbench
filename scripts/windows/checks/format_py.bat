@echo off
set "RUN_TITLE=Python Format"
set "RUN_MODULE=src.review.tools.format_py"
call "%~dp0../_run.bat" %*
exit /b %ERRORLEVEL%
