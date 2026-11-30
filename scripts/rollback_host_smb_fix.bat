@echo off
setlocal
echo NPI SMB tooling rollback - restore the exact backed-up tooling only.
echo Stop the host with Ctrl+C and wait for start_host.bat to finish first.
set /p "HOST_ROOT=Paste the same existing host folder (without quotes): "
if not exist "%HOST_ROOT%\python_portable\python.exe" (
    echo ERROR: The existing portable host folder was not found.
    pause
    exit /b 1
)
"%HOST_ROOT%\python_portable\python.exe" -B "%~dp0patch_host_smb.py" --host-root "%HOST_ROOT%" --rollback
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" echo ERROR: Rollback refused or failed. Read the error above.
pause
exit /b %RESULT%
