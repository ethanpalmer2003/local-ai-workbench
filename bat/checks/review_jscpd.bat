@echo off
rem Duplicate blocks through jscpd; the report path is printed when it finishes.
set "RUN_TITLE=Duplicate Blocks (jscpd)"
set "RUN_MODULE=scripts.review.lists.jscpd_report"
call "%~dp0..\_run.bat" %*
exit /b %ERRORLEVEL%
