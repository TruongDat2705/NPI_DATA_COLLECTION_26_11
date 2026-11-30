@echo off
setlocal
cd /d "%~dp0"
echo ============================================================
echo NPI - fresh offline host setup and supervised startup
echo Keep the old app folder as backup. Stop the old app first.
echo First run: type NEW, then create your own Admin account.
echo Later runs: reuse the adopted runtime; no database reset.
echo ============================================================
if not exist "python_portable\python.exe" (
    echo ERROR: Extract the complete fresh host ZIP to a local folder.
    pause
    exit /b 1
)
"python_portable\python.exe" -u scripts\install_fresh_host.py %*
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" echo ERROR: Setup or supervisor stopped with code %RESULT%. Read the error above.
pause
exit /b %RESULT%
