@echo off
setlocal
cd /d "%~dp0"

set "POWERSHELL_EXE=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
set "WHERE_EXE=%SystemRoot%\System32\where.exe"

set "PYTHON_EXE="
if exist "%~dp0.venv\Scripts\python.exe" set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if not defined PYTHON_EXE (
    for /f "delims=" %%I in ('call "%WHERE_EXE%" python 2^>nul') do if not defined PYTHON_EXE set "PYTHON_EXE=%%I"
)
if not defined PYTHON_EXE (
    echo Python was not found. Create .venv or install dependencies and add Python to PATH.
    pause
    exit /b 1
)

if not defined PORT set "PORT=9172"
set "NPI_VALID_PORT="
for /f "usebackq delims=" %%I in (`call "%POWERSHELL_EXE%" -NoProfile -Command "$p = $env:PORT.Trim(); if ($p -match '^[0-9]{1,5}$' -and [int]$p -ge 1 -and [int]$p -le 65535) { [Console]::WriteLine([int]$p) }"`) do set "NPI_VALID_PORT=%%I"
if not defined NPI_VALID_PORT (
    echo Invalid PORT value. PORT must be an integer between 1 and 65535.
    pause
    exit /b 1
)
set "PORT=%NPI_VALID_PORT%"

set "NPI_LAN_IP="
if not defined HOST (
    for /f "usebackq delims=" %%I in (`call "%POWERSHELL_EXE%" -NoProfile -Command "$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -match '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[0-1])\.)' -and $_.PrefixOrigin -ne 'WellKnown' }; ($ips | Select-Object -First 1 -ExpandProperty IPAddress)" 2^>nul`) do set "NPI_LAN_IP=%%I"
)
if not defined HOST (
    set /p "NPI_LAN_IP=Enter this computer's private LAN IP [%NPI_LAN_IP%]: "
)

set "NPI_VALID_IP="
for /f "usebackq delims=" %%I in (`call "%POWERSHELL_EXE%" -NoProfile -Command "$raw = if ($env:HOST) { $env:HOST } else { $env:NPI_LAN_IP }; if (-not $raw) { exit 1 }; $ip = $raw.Trim(); $addr = $null; if ($ip -notmatch '^[0-9.]+$' -or -not [System.Net.IPAddress]::TryParse($ip, [ref]$addr) -or $addr.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) { exit 1 }; $b = $addr.GetAddressBytes(); $isPrivate = ($b[0] -eq 10) -or ($b[0] -eq 172 -and $b[1] -ge 16 -and $b[1] -le 31) -or ($b[0] -eq 192 -and $b[1] -eq 168); if (-not $isPrivate) { exit 1 }; [Console]::WriteLine($addr.IPAddressToString)"`) do set "NPI_VALID_IP=%%I"
if not defined NPI_VALID_IP (
    echo Enter a valid private RFC1918 IPv4 address. Example: 192.168.1.50 or 10.0.0.25
    pause
    exit /b 1
)

if defined SECRET_KEY (
    "%POWERSHELL_EXE%" -NoProfile -Command "if ($env:SECRET_KEY.Length -lt 32) { exit 1 }"
    if errorlevel 1 (
        echo SECRET_KEY is too short. Use a random secret of at least 32 characters.
        pause
        exit /b 1
    )
) else (
    echo NOTE: SECRET_KEY is not set; using an ephemeral random key ^(restarting signs out users^).
    echo       Set a persistent SECRET_KEY ^(32+ chars^) in the host environment for persistent sessions.
)

set "HOST=%NPI_VALID_IP%"
set "NPI_ALLOW_INSECURE_LAN_HTTP=1"

echo.
echo WARNING: HTTP is unencrypted. Use only on a trusted private LAN.
echo Do not use public Wi-Fi or expose port %PORT% to the Internet.
echo Other users connect to: http://%HOST%:%PORT%
echo Keep this window open while the server is in use.
echo.

"%PYTHON_EXE%" -u "%~dp0server.py"
pause
