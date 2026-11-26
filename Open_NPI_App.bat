@echo off
setlocal

rem Use the HTTPS URL configured for the host's reverse proxy.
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

if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" (
    start "" "%ProgramFiles%\Google\Chrome\Application\chrome.exe" --app="%NPI_LOGIN_URL%"
    exit /b 0
)

start "" "%NPI_LOGIN_URL%"
