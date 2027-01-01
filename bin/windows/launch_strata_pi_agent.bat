@echo off
set "RUN_TITLE=Strata Pi"
set "RUN_MODULE=src.launchers.strata.strata_pi"
call "%~dp0../../scripts/windows/_run.bat" %*
exit /b %ERRORLEVEL%
