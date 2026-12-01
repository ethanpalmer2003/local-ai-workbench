@echo off
setlocal
title Repository Review
call "%~dp0..\..\bat\_root.bat" "%~dp0..\.." %~nx0
if errorlevel 1 exit /b 2
".venv\Scripts\python.exe" -m scripts.review --all --manual
set "REVIEW_EXIT=%ERRORLEVEL%"
popd
exit /b %REVIEW_EXIT%
