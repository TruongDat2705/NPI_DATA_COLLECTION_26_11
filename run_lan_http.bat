@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE="
if exist ".venv\Scripts\python.exe" set "PYTHON_EXE=.venv\Scripts\python.exe"
if not defined PYTHON_EXE (
    for /f "delims=" %%I in ('where python 2^>nul') do if not defined PYTHON_EXE set "PYTHON_EXE=%%I"
)
if not defined PYTHON_EXE (
    echo Python was not found. Create .venv or install dependencies and add Python to PATH.
    pause
    exit /b 1
)

if not defined PORT set "PORT=9172"
set "NPI_LAN_IP=%HOST%"
if not defined NPI_LAN_IP (
    for /f "usebackq delims=" %%I in (`powershell -NoProfile -Command "$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -match '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[0-1])\.)' -and $_.PrefixOrigin -ne 'WellKnown' }; ($ips | Select-Object -First 1 -ExpandProperty IPAddress)" 2^>nul`) do set "NPI_LAN_IP=%%I"
)
if not defined HOST (
    set /p "NPI_LAN_IP=Enter this computer's private LAN IP [%NPI_LAN_IP%]: "
)
if not defined NPI_LAN_IP (
    echo No private LAN IP entered. Example: 192.168.1.50 or 10.0.0.25
    pause
    exit /b 1
)

set "HOST=%NPI_LAN_IP%"
set "NPI_ALLOW_INSECURE_LAN_HTTP=1"

echo.
echo WARNING: HTTP is unencrypted. Use only on a trusted private LAN.
echo Do not use public Wi-Fi or expose port %PORT% to the Internet.
echo Other users connect to: http://%HOST%:%PORT%
echo Keep this window open while the server is in use.
echo.

"%PYTHON_EXE%" -u server.py
pause
