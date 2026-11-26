@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install the project dependencies and add Python to PATH.
    pause
    exit /b 1
)

set "NPI_LAN_IP=10.240.53.133"
set /p "NPI_LAN_IP=Enter this computer's private LAN IP [%NPI_LAN_IP%]: "
if not defined NPI_LAN_IP set "NPI_LAN_IP=10.240.53.133"

set "HOST=%NPI_LAN_IP%"
set "NPI_ALLOW_INSECURE_LAN_HTTP=1"

echo.
echo WARNING: HTTP is unencrypted. Use only on a trusted private LAN.
echo Do not use public Wi-Fi or expose port 9172 to the Internet.
echo Other users connect to: http://%HOST%:9172
echo Keep this window open while the server is in use.
echo.

python -u server.py
pause
