@echo off
rem Working LLM engines: a short arm for llama.cpp, Strata/Avalon and the Lemonade/Kobold stacks.
set "RUN_TITLE=Retest working LLM engines"
set "RUN_MODULE=scripts.benchmarks.inference_engines.retest_llm_engines"
call "%~dp0..\_run.bat" --set working %*
exit /b %ERRORLEVEL%
