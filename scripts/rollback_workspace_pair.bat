@echo off
setlocal
echo NPI workspace pair code rollback - no database restore.
echo Stop existing host with Ctrl+C and wait for shutdown first.
set /p "HOST_ROOT=Paste same existing host folder (without quotes): "
if not exist "%HOST_ROOT%\python_portable\python.exe" (
    echo ERROR: Existing portable host not found.
    pause
    exit /b 1
)
"%HOST_ROOT%\python_portable\python.exe" -B "%~dp0upgrade_host_pair.py" --host-root "%HOST_ROOT%" --rollback
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" echo ERROR: Rollback refused or failed. Read the error above.
pause
exit /b %RESULT%
