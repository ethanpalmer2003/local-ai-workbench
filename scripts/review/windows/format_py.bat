@echo off
rem Format the Python this change touched. --all formats the whole repository.
setlocal
title Python Format
call "%~dp0../../../bat/windows/_root.bat" "%~dp0../../.." %~nx0
if errorlevel 1 exit /b 2
".venv/Scripts/python.exe" -m scripts.review.tools.format_py %*
set "FORMAT_EXIT=%ERRORLEVEL%"
popd
exit /b %FORMAT_EXIT%
