@echo off
setlocal
cd /d "%~dp0"

set "POWERSHELL_EXE=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
set "WHERE_EXE=%SystemRoot%\System32\where.exe"

set "NPI_PYTHON="
if exist "%~dp0.venv\Scripts\python.exe" set "NPI_PYTHON=%~dp0.venv\Scripts\python.exe"
if not defined NPI_PYTHON (
    for /f "delims=" %%I in ('call "%WHERE_EXE%" python 2^>nul') do if not defined NPI_PYTHON set "NPI_PYTHON=%%I"
)
if not defined NPI_PYTHON (
    echo Python was not found. Create .venv or install Python and add it to PATH.
    pause
    exit /b 1
)

set "HOST=127.0.0.1"
set "NPI_ALLOW_INSECURE_LAN_HTTP="
if not defined PORT set "PORT=9172"
set "NPI_VALID_PORT="
for /f "usebackq delims=" %%I in (`call "%POWERSHELL_EXE%" -NoProfile -Command "$p = $env:PORT.Trim(); if ($p -match '^[0-9]{1,5}$' -and [int]$p -ge 1 -and [int]$p -le 65535) { [Console]::WriteLine([int]$p) }"`) do set "NPI_VALID_PORT=%%I"
if not defined NPI_VALID_PORT (
    echo Invalid PORT value. PORT must be an integer between 1 and 65535.
    pause
    exit /b 1
)
set "PORT=%NPI_VALID_PORT%"

if defined SECRET_KEY (
    "%POWERSHELL_EXE%" -NoProfile -Command "if ($env:SECRET_KEY.Length -lt 32) { exit 1 }"
    if errorlevel 1 (
        echo SECRET_KEY is too short. Use a random secret of at least 32 characters.
        pause
        exit /b 1
    )
)

set "NPI_URL_FILE=%~dp0NPI_URL.txt"
set "NPI_LOGIN_URL="
for /f "usebackq delims=" %%I in (`call "%POWERSHELL_EXE%" -NoProfile -Command "$raw = if (Test-Path -LiteralPath $env:NPI_URL_FILE) { [System.IO.File]::ReadAllText($env:NPI_URL_FILE).Trim() } else { 'http://127.0.0.1:' + $env:PORT }; $uri = $null; if (-not $raw -or $raw -notmatch '^https?://[A-Za-z0-9._:\-\[\]]+(/[A-Za-z0-9._~/-]*)?$' -or -not [Uri]::TryCreate($raw, [UriKind]::Absolute, [ref]$uri) -or $uri.Scheme -notin @('http','https') -or -not $uri.Host -or $uri.UserInfo -or $uri.Query -or $uri.Fragment) { exit 1 }; $u = $raw.TrimEnd('/'); if ($u -notmatch '/login$') { $u = $u + '/login' }; [Console]::WriteLine($u)"`) do set "NPI_LOGIN_URL=%%I"
if not defined NPI_LOGIN_URL (
    echo NPI_URL.txt must contain a valid http:// or https:// URL without credentials, query, fragment, or spaces.
    pause
    exit /b 1
)

echo Starting NPI Data Collection System on this computer.
echo This demo server is local-only at http://%HOST%:%PORT%.
echo For opt-in, unencrypted LAN access use run_lan_http.bat instead.
echo Keep this window open while the server is in use.

start "NPI Data Collection Server" /min "%NPI_PYTHON%" -u "%~dp0server.py"

"%POWERSHELL_EXE%" -NoProfile -Command "$ErrorActionPreference='Stop'; $url = $env:NPI_LOGIN_URL; for ($i = 0; $i -lt 120; $i++) { try { $response = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 2; if ($response.StatusCode -lt 400) { exit 0 } } catch { } Start-Sleep -Seconds 1 }; exit 1"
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
