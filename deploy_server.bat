@echo off
rem Deploys and starts NPI Data Collection on a LAN server without administrator rights.
rem Usage: deploy_server.bat [HOST_IP] [PORT]
setlocal
cd /d "%~dp0"

set "NPI_HOST=10.240.31.112"
set "NPI_PORT=9172"
set "PORTABLE_ZIP_URL=https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip"
set "GET_PIP_URL=https://bootstrap.pypa.io/get-pip.py"
if not "%~1"=="" set "NPI_HOST=%~1"
if not "%~2"=="" set "NPI_PORT=%~2"
set "VENV_PYTHON=%~dp0.venv\Scripts\python.exe"
set "PORTABLE_DIR=%~dp0python_portable"
set "PORTABLE_PYTHON=%~dp0python_portable\python.exe"
set "VERSION_CHECK=import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
set "APP_PYTHON="

echo ============================================================
echo  NPI Data Collection - server deployment
echo  Host: %NPI_HOST%   Port: %NPI_PORT%
echo ============================================================
echo.

echo [1/6] Preparing Python...
if exist "%VENV_PYTHON%" (
    "%VENV_PYTHON%" -c "%VERSION_CHECK%" >nul 2>nul
    if errorlevel 1 (
        echo       Existing .venv does not work on this computer. Removing it.
        rmdir /s /q ".venv"
    ) else (
        set "APP_PYTHON=%VENV_PYTHON%"
        echo       Using .venv
        goto dependencies
    )
)
if exist "%PORTABLE_PYTHON%" (
    "%PORTABLE_PYTHON%" -c "%VERSION_CHECK%" >nul 2>nul
    if not errorlevel 1 (
        set "APP_PYTHON=%PORTABLE_PYTHON%"
        echo       Using portable Python in python_portable
        goto dependencies
    )
    echo       Existing python_portable is broken. Rebuilding it.
    rmdir /s /q "%PORTABLE_DIR%"
)

call :find_python
if defined PY_CMD (
    echo       Creating .venv with %PY_CMD%
    %PY_CMD% -m venv ".venv"
    if not errorlevel 1 (
        set "APP_PYTHON=%VENV_PYTHON%"
        goto dependencies
    )
    echo       Could not create .venv. Falling back to portable Python.
)

rem Portable Python needs no installer, so it works where policy blocks per-user MSI installs.
call :setup_portable_python
if not defined APP_PYTHON (
    echo.
    echo ERROR: Could not prepare Python.
    echo If this server has no Internet access, copy these files next to this script:
    echo     python-3.11.9-embed-amd64.zip   from %PORTABLE_ZIP_URL%
    echo     get-pip.py                      from %GET_PIP_URL%
    echo and a "wheels" folder ^(see the command printed in step 2^), then run this file again.
    goto fail
)

:dependencies
echo [2/6] Checking Python packages...
"%APP_PYTHON%" -c "import flask, flask_login, waitress, openpyxl, PIL, argon2" >nul 2>nul
if not errorlevel 1 (
    echo       Packages are installed.
    goto database
)
if exist "wheels\" (
    echo       Installing packages from the local wheels folder...
    "%APP_PYTHON%" -m pip install --no-warn-script-location --no-index --find-links wheels -r requirements.txt
) else (
    echo       Installing packages from the Internet...
    "%APP_PYTHON%" -m pip install --no-warn-script-location -r requirements.txt
)
if errorlevel 1 (
    echo.
    echo ERROR: Package installation failed. If this server has no Internet access,
    echo on a computer with Internet run:
    echo     python -m pip download pip -r requirements.txt -d wheels --only-binary=:all: --python-version 3.11 --platform win_amd64
    echo then copy the "wheels" folder here and run this file again.
    goto fail
)

:database
echo [3/6] Checking the database...
if exist "data\npi_requests.db" (
    echo       Existing database found.
) else (
    echo       No database found. Creating a new one.
    "%APP_PYTHON%" scripts\init_database.py
    if errorlevel 1 goto fail
    echo       Create the first Administrator account:
    "%APP_PYTHON%" scripts\create_admin.py
    if errorlevel 1 goto fail
)

echo [4/6] Preparing a persistent secret key...
if defined SECRET_KEY goto network
if not exist "data\secret_key.txt" (
    "%APP_PYTHON%" -c "import secrets; print(secrets.token_hex(32))" > "data\secret_key.txt"
    if errorlevel 1 goto fail
)
set /p SECRET_KEY=<"data\secret_key.txt"
if not defined SECRET_KEY (
    echo ERROR: data\secret_key.txt is empty. Delete it and run this file again.
    goto fail
)

:network
echo [5/6] Checking IP address and port...
powershell -NoProfile -Command "if (Get-NetIPAddress -AddressFamily IPv4 -IPAddress '%NPI_HOST%' -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"
if errorlevel 1 (
    echo ERROR: %NPI_HOST% is not an IP address of this computer. Available addresses:
    powershell -NoProfile -Command "Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '169.254.*' } | ForEach-Object { '    ' + $_.IPAddress }"
    echo Run: deploy_server.bat ^<correct-ip^> %NPI_PORT%
    goto fail
)
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort %NPI_PORT% -State Listen -ErrorAction SilentlyContinue) { exit 1 } else { exit 0 }"
if errorlevel 1 (
    echo ERROR: Port %NPI_PORT% is already in use. The server may already be running:
    echo     open http://%NPI_HOST%:%NPI_PORT%
    echo Otherwise close the other program or run: deploy_server.bat %NPI_HOST% ^<other-port^>
    goto fail
)

echo [6/6] Starting the server...
set "HOST=%NPI_HOST%"
set "PORT=%NPI_PORT%"
set "NPI_ALLOW_INSECURE_LAN_HTTP=1"
set "NPI_APP_URL=http://%NPI_HOST%:%NPI_PORT%"

start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for ($i = 0; $i -lt 60; $i++) { try { Invoke-WebRequest -Uri '%NPI_APP_URL%/login' -UseBasicParsing -TimeoutSec 2 | Out-Null; Start-Process '%NPI_APP_URL%/login'; exit } catch { Start-Sleep -Seconds 1 } }"

echo.
echo ============================================================
echo  Users open:  %NPI_APP_URL%
echo  Test from another computer (PowerShell):
echo     Test-NetConnection %NPI_HOST% -Port %NPI_PORT%
echo  If it fails, ask IT to allow inbound TCP %NPI_PORT% on this server.
echo.
echo  WARNING: HTTP is unencrypted. Use only on the internal network.
echo  Keep this window open. Closing it stops the server.
echo ============================================================
echo.
"%APP_PYTHON%" -u server.py
echo.
echo The server has stopped.
goto fail


:find_python
set "PY_CMD="
py -3 -c "%VERSION_CHECK%" >nul 2>nul
if not errorlevel 1 (
    set "PY_CMD=py -3"
    exit /b 0
)
python -c "%VERSION_CHECK%" >nul 2>nul
if not errorlevel 1 (
    set "PY_CMD=python"
    exit /b 0
)
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
    if exist "%%D\python.exe" (
        "%%D\python.exe" -c "%VERSION_CHECK%" >nul 2>nul
        if not errorlevel 1 set PY_CMD="%%D\python.exe"
    )
)
exit /b 0


:setup_portable_python
echo       No usable Python found. Setting up portable Python in python_portable...
set "PORTABLE_ZIP="
for %%F in ("%~dp0python-3.*-embed-amd64.zip") do set "PORTABLE_ZIP=%%~fF"
if defined PORTABLE_ZIP echo       Using local package: %PORTABLE_ZIP%
if not defined PORTABLE_ZIP (
    set "PORTABLE_ZIP=%TEMP%\npi-python-embed-amd64.zip"
    echo       Downloading %PORTABLE_ZIP_URL%
    powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest -Uri '%PORTABLE_ZIP_URL%' -OutFile $env:PORTABLE_ZIP -UseBasicParsing"
    if errorlevel 1 (
        echo       Download failed.
        exit /b 0
    )
)
powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; Expand-Archive -LiteralPath $env:PORTABLE_ZIP -DestinationPath $env:PORTABLE_DIR -Force"
if errorlevel 1 (
    echo       Could not extract %PORTABLE_ZIP%.
    exit /b 0
)
rem Enable site-packages and add the project folder; the embeddable build ignores the script directory.
powershell -NoProfile -Command "$p = Get-ChildItem -Path $env:PORTABLE_DIR -Filter 'python*._pth' | Select-Object -First 1; $c = @(Get-Content $p.FullName) -replace '^#\s*import site', 'import site'; if ($c -notcontains '..') { $c += '..' }; Set-Content -Path $p.FullName -Value $c -Encoding ASCII"
if errorlevel 1 (
    echo       Could not configure portable Python.
    exit /b 0
)
"%PORTABLE_PYTHON%" -c "%VERSION_CHECK%" >nul 2>nul
if errorlevel 1 (
    echo       Portable Python cannot run on this computer. It may be blocked by policy.
    exit /b 0
)
set "GET_PIP=%~dp0get-pip.py"
if not exist "%GET_PIP%" (
    set "GET_PIP=%TEMP%\npi-get-pip.py"
    echo       Downloading %GET_PIP_URL%
    powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest -Uri '%GET_PIP_URL%' -OutFile $env:GET_PIP -UseBasicParsing"
    if errorlevel 1 (
        echo       Download failed.
        exit /b 0
    )
)
echo       Installing pip...
if exist "%~dp0wheels\" (
    "%PORTABLE_PYTHON%" "%GET_PIP%" --no-warn-script-location --no-index --find-links "%~dp0wheels"
) else (
    "%PORTABLE_PYTHON%" "%GET_PIP%" --no-warn-script-location
)
if errorlevel 1 (
    echo       Could not install pip.
    exit /b 0
)
set "APP_PYTHON=%PORTABLE_PYTHON%"
exit /b 0

:fail
echo.
pause
exit /b 1
