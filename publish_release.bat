@echo off
rem One-command release: runs tests, builds and publishes the next version to SMB.
rem Usage: publish_release.bat [--notes "What changed"] [--install] [--install-only] [--version X.Y.Z] [--build-only]
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe") else (set "PY=python")
rem Double-click (no arguments): publish the next version without running tests and install it on the host.
if "%~1"=="" (
  "%PY%" scripts\publish_release.py --install --skip-tests
) else (
  "%PY%" scripts\publish_release.py %*
)
set "CODE=%ERRORLEVEL%"
pause
exit /b %CODE%
