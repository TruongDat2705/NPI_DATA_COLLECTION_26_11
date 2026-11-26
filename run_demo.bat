@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    set NPI_PYTHON="%~dp0.venv\Scripts\python.exe"
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo Python was not found. Create .venv or install Python and add it to PATH.
        pause
        exit /b 1
    )
    set NPI_PYTHON=python
)

set "NPI_URL=http://127.0.0.1:9172"
if exist "%~dp0NPI_URL.txt" (
    for /f "usebackq delims=" %%I in ("%~dp0NPI_URL.txt") do set "NPI_URL=%%I"
)
set "NPI_LOGIN_URL=%NPI_URL%"
if not "%NPI_LOGIN_URL:~-1%"=="/" (
    set "NPI_LOGIN_URL=%NPI_LOGIN_URL%/login"
) else (
    set "NPI_LOGIN_URL=%NPI_LOGIN_URL%login"
)

echo Starting NPI Data Collection System on this computer.
echo This demo server is local-only at http://127.0.0.1:9172.
echo For opt-in, unencrypted LAN access use run_lan_http.bat instead.
echo Keep this window open while the server is in use.

start "NPI Data Collection Server" /min %NPI_PYTHON% "%~dp0server.py"

powershell -NoProfile -Command "$ErrorActionPreference='Stop'; $url = '%NPI_LOGIN_URL%'; for ($i = 0; $i -lt 120; $i++) { try { $response = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 2; if ($response.StatusCode -lt 400) { exit 0 } } catch { } Start-Sleep -Seconds 1 }; exit 1"
if errorlevel 1 (
    echo.
    echo The backend did not become ready in time.
    echo Check whether the server started successfully and the URL is reachable.
    pause
    exit /b 1
)

start "" "%NPI_LOGIN_URL%"

echo.
echo To stop the server, close the minimized "NPI Data Collection Server" window.
pause