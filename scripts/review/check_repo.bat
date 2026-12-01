@echo off
setlocal
title Repository Review
pushd "%~dp0..\.."
if not exist pyproject.toml (
    echo [FAIL] %~nx0 derived the checkout at "%CD%", which has no pyproject.toml.
    popd
    exit /b 2
)
".venv\Scripts\python.exe" -m scripts.review --all --manual
set "REVIEW_EXIT=%ERRORLEVEL%"
popd
exit /b %REVIEW_EXIT%
