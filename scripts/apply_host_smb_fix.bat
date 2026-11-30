@echo off
setlocal
echo NPI SMB tooling patch - no Windows administrator rights required.
echo Stop the host with Ctrl+C and wait for start_host.bat to finish first.
echo Do NOT delete the host folder or runtime.
set /p "HOST_ROOT=Paste the existing extracted host folder (without quotes): "
if not exist "%HOST_ROOT%\python_portable\python.exe" (
    echo ERROR: The existing portable host folder was not found.
    pause
    exit /b 1
)
"%HOST_ROOT%\python_portable\python.exe" -B "%~dp0patch_host_smb.py" --host-root "%HOST_ROOT%"
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" echo ERROR: Patch failed. Read the error above; do not reinstall or reset runtime.
pause
exit /b %RESULT%
