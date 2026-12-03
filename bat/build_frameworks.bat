@echo off
rem Check or run the hand-built frameworks: AudioCpp HIP, Avalon, HRX and the RDNA tree.
rem Without --build it prints status only; add --build to compile.
set "RUN_TITLE=Framework Builds"
set "RUN_MODULE=scripts.download.frameworks.build_frameworks"
call "%~dp0_run.bat" %*
exit /b %ERRORLEVEL%
