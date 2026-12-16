@echo off
rem Broken LLM engines only: Loom and HRX. The default retest. A pass means one now works.
set "RUN_TITLE=Retest broken LLM engines"
set "RUN_MODULE=scripts.benchmarks.inference_engines.retest_llm_engines"
call "%~dp0../_run.bat" --set broken %*
exit /b %ERRORLEVEL%
