@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "NPI_HOST=C:\Users\zbrzyy\NPI\NPI_DATA_COLLECTION"
set "NPI_PYTHON=C:\Users\zbrzyy\NPI\python_portable\python.exe"
set "NPI_SCRIPT=%~dp0scripts\migrate_shared_python.py"
if not exist "%NPI_PYTHON%" goto missing
if not exist "%NPI_SCRIPT%" goto missing
if /i "%~1"=="--rollback" goto rollback
if not "%~1"=="" if /i not "%~1"=="--check" goto usage
echo Checking the existing host. No production files have changed yet.
"%NPI_PYTHON%" -B "%NPI_SCRIPT%" check --host-root "%NPI_HOST%" --bundle "%~dp0" --check-startup
if errorlevel 1 goto failed
if /i "%~1"=="--check" goto success
echo Stop the host and exit the old Host Manager before continuing.
choice /c YN /n /m "Host and old Manager stopped? [Y/N] "
if errorlevel 2 goto cancelled
:prepare
"%NPI_PYTHON%" -B "%NPI_SCRIPT%" prepare --host-root "%NPI_HOST%" --bundle "%~dp0" --confirm-stopped
if errorlevel 1 goto failed
"%NPI_PYTHON%" -B "%NPI_SCRIPT%" install-manager --host-root "%NPI_HOST%" --bundle "%~dp0" --confirm-stopped
if errorlevel 1 goto failed
echo Starting the updated Manager from %LOCALAPPDATA%\NPI Host Manager\NPI Host Manager.exe
start "" "%LOCALAPPDATA%\NPI Host Manager\NPI Host Manager.exe" --background
:verify
"%NPI_PYTHON%" -B "%NPI_SCRIPT%" verify --host-root "%NPI_HOST%" --wait-seconds 90
if errorlevel 1 goto failed
"%NPI_PYTHON%" -B "%NPI_SCRIPT%" cleanup --host-root "%NPI_HOST%"
if errorlevel 1 goto cleanupwarning
echo Update completed and old SMB releases cleaned.
goto success
:rollback
echo Stop the host and exit Host Manager before continuing.
choice /c YN /n /m "Host and Manager stopped? [Y/N] "
if errorlevel 2 goto cancelled
"%NPI_PYTHON%" -B "%NPI_SCRIPT%" rollback --host-root "%NPI_HOST%" --confirm-stopped
if errorlevel 1 goto failed
echo Previous App and Manager restored. Database was not restored.
start "" "%LOCALAPPDATA%\NPI Host Manager\NPI Host Manager.exe" --background
goto success
:missing
echo Missing Python or migration files. No changes were made.
goto failed
:usage
echo Usage: NPI_Migrate.bat [--check ^| --rollback]
goto failed
:cleanupwarning
echo App is ready, but SMB cleanup did not complete. Check permissions and logs.
goto success
:cancelled
echo Cancelled. No update was applied.
pause
exit /b 1
:failed
echo Operation failed. Keep this output; do not retry or restart the old Manager blindly.
pause
exit /b 1
:success
pause
exit /b 0