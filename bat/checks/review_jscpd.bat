@echo off
rem Duplicate blocks through jscpd. Every duplicated logic block fails.
set "RUN_TITLE=Duplicate Blocks (jscpd)"
set "RUN_MODULE=scripts.review.registries.jscpd_report"
call "%~dp0../_run.bat" %*
exit /b %ERRORLEVEL%
