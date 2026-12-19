@echo off
rem Inventory ROCm installs on this machine: location, kind, version, size and project references.
rem Read-only. --json prints machine-readable rows, --no-sizes skips walking each tree.

set "RUN_TITLE=ROCm Inventory"
set "RUN_MODULE=scripts.review.audit.windows.rocm_inventory"
call "%~dp0../_run.bat" %*
exit /b %ERRORLEVEL%
