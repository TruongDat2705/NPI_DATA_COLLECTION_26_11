@echo off
setlocal
echo NPI workspace pair upgrade - no Windows Admin required.
echo Stop existing host with Ctrl+C and wait for shutdown first.
echo Keep runtime and old releases. Do not reinstall.
set /p "HOST_ROOT=Paste existing host folder (without quotes): "
if not exist "%HOST_ROOT%\python_portable\python.exe" (
    echo ERROR: Existing portable host not found.
    pause
    exit /b 1
)
"%HOST_ROOT%\python_portable\python.exe" -B "%~dp0upgrade_host_pair.py" --host-root "%HOST_ROOT%"
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" echo ERROR: Upgrade refused or failed. Read the error above.
pause
exit /b %RESULT%
