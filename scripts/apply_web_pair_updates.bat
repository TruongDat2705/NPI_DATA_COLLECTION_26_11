@echo off
setlocal
echo Stop the host with Ctrl+C and wait for shutdown first.
echo Do not delete the host or runtime folders.
set /p "HOST_ROOT=Paste the existing host folder (without quotes): "
if not exist "%HOST_ROOT%\python_portable\python.exe" (
    echo ERROR: Existing portable host not found.
    pause
    exit /b 1
)
"%HOST_ROOT%\python_portable\python.exe" -B "%~dp0patch_host_pair_updates.py" --host-root "%HOST_ROOT%"
if errorlevel 1 (
    echo ERROR: Supervisor patch failed. Read the error; do not reinstall.
    pause
    exit /b 1
)
"%HOST_ROOT%\python_portable\python.exe" -B "%~dp0upgrade_web_pair_baseline.py" --host-root "%HOST_ROOT%"
if errorlevel 1 (
    echo ERROR: Pair upgrade failed. The tooling patch remains installed.
    echo Do not restart or retry blindly. Review the error and instructions.
    pause
    exit /b 1
)
echo Update prepared. Start the existing start_host.bat and verify the web app.
pause