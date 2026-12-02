@echo off
rem Double-click: install the latest release already published on SMB onto the host (no build, no tests).
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe") else (set "PY=python")
"%PY%" scripts\publish_release.py --install-only
set "CODE=%ERRORLEVEL%"
pause
exit /b %CODE%
