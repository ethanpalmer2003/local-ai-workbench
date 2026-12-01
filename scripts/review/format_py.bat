@echo off
rem Format the Python this change touched; --all formats the whole repository.
setlocal
title Python Format
pushd "%~dp0..\.."
if not exist pyproject.toml (
    echo [FAIL] %~nx0 derived the checkout at "%CD%", which has no pyproject.toml.
    popd
    exit /b 2
)
".venv\Scripts\python.exe" -m scripts.review.format_py %*
set "FORMAT_EXIT=%ERRORLEVEL%"
popd
exit /b %FORMAT_EXIT%
