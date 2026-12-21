@echo off
rem Practice stack vs Lemonade vs KoboldCpp: chat, Kokoro speech and recognition, one stack at a time.
rem Reports land in the benchmark output tree. The module covers the log, so nothing is teed here.

set "RUN_TITLE=Language practice comparison"
set "RUN_MODULE=scripts.benchmarks.language.framework_compare"
call "%~dp0../_run.bat" %*
exit /b %ERRORLEVEL%
