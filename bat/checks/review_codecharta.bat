@echo off
rem Write cc.json for the CodeCharta tree and dependency views.
set "RUN_TITLE=CodeCharta Map"
set "RUN_MODULE=scripts.review.registries.codecharta --write"
call "%~dp0../_run.bat" %*
exit /b %ERRORLEVEL%
