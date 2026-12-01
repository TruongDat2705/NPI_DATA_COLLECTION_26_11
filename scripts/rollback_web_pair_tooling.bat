@echo off
setlocal
echo Stop the host with Ctrl+C and wait for shutdown first.
set /p "HOST_ROOT=Paste the same host folder (without quotes): "
if not exist "%HOST_ROOT%\python_portable\python.exe" (
    echo ERROR: Existing portable host not found.
    pause
    exit /b 1
)
"%HOST_ROOT%\python_portable\python.exe" -B "%~dp0patch_host_pair_updates.py" --host-root "%HOST_ROOT%" --rollback
if errorlevel 1 echo ERROR: Tooling rollback failed. Read the error and do not continue.
pause