@echo off
setlocal
cd /d "%~dp0"
rem Usage: run_smb_release.bat VERSION [HOST] [PORT]
set "RELEASE_SHARE=\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases"
set "HOST=10.240.31.112"
set "PORT=9172"
set "PYTHON=%~dp0python_portable\python.exe"
if not exist "%PYTHON%" set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo ERROR: Prepare Python with deploy_server.bat first, then stop that server.
    goto fail
)
set "VERSION=%~1"
if not defined VERSION set /p "VERSION=Release version, for example 1.0.0: "
if not "%~2"=="" set "HOST=%~2"
if not "%~3"=="" set "PORT=%~3"
"%PYTHON%" -c "import re,sys; sys.exit(0 if re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)',sys.argv[1]) else 1)" "%VERSION%"
if errorlevel 1 (
    echo ERROR: Invalid version.
    goto fail
)
"%PYTHON%" scripts\release_app.py stage "%RELEASE_SHARE%\NPI-v%VERSION%.zip" --cache "%~dp0releases"
if errorlevel 1 goto fail
echo.
echo Staged v%VERSION% locally. No production data has been changed.
echo Stop the old app with Ctrl+C before continuing.
echo Confirm the release was tested, schema is compatible, and all writers are stopped.
set "CONFIRM="
set /p "CONFIRM=Type YES to back up and start the release: "
if not "%CONFIRM%"=="YES" (
    echo Cancelled. The old app was not stopped by this script.
    exit /b 1
)
"%PYTHON%" scripts\release_app.py run "%VERSION%" --cache "%~dp0releases" --runtime "%~dp0." --host "%HOST%" --port "%PORT%" --confirm-reviewed
if errorlevel 1 goto fail
exit /b 0
:fail
echo.
echo Deployment did not complete. Read the error above; no automatic rollback was attempted.
pause
exit /b 1
