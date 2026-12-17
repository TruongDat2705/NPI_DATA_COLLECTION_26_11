@echo off
rem One-command release: runs tests, builds and publishes the next version to SMB.
rem Usage: publish_release.bat [--notes "What changed"] [--install | --install-only | --host-only] [--version X.Y.Z] [--build-only]
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe") else (set "PY=python")
rem Double-click (no arguments): run tests and publish without installing.
if "%~1"=="" (
  "%PY%" scripts\publish_release.py
) else (
  "%PY%" scripts\publish_release.py %*
)
set "CODE=%ERRORLEVEL%"
pause
exit /b %CODE%
