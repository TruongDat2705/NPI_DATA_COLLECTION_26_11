@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" scripts\host_supervisor.py %*
) else if exist "python_portable\python.exe" (
  "python_portable\python.exe" scripts\host_supervisor.py %*
) else (
  python scripts\host_supervisor.py %*
)
exit /b %errorlevel%
