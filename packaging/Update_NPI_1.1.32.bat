@echo off
setlocal
set "NPI_PACKAGE=\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\host-tools\NPI-shared-python-migration-v1.1.32.zip"
set "NPI_CHECKSUM=62c9af07f8ef1531406d509487568bf21226bbdce7f8ef2cb6854895063d43b8"
set "NPI_MODE=update"
if /i "%~1"=="--check" set "NPI_MODE=check"
if /i "%~1"=="--rollback" set "NPI_MODE=rollback"
if not "%~1"=="" if /i not "%~1"=="--check" if /i not "%~1"=="--rollback" goto usage
echo Downloading reviewed NPI update from SMB...
powershell.exe -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; if (-not $env:LOCALAPPDATA) {throw 'LOCALAPPDATA is required'}; $parent=Join-Path $env:LOCALAPPDATA 'NPI Updates'; $stage=Join-Path $parent ('1.1.32-'+[guid]::NewGuid().ToString('N')); New-Item -ItemType Directory -Path $stage -ErrorAction Stop | Out-Null; $zip=Join-Path $stage 'bundle.zip'; Copy-Item -LiteralPath $env:NPI_PACKAGE -Destination $zip -ErrorAction Stop; if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $env:NPI_CHECKSUM) {throw 'Bundle checksum mismatch'}; $kit=Join-Path $stage 'kit'; Expand-Archive -LiteralPath $zip -DestinationPath $kit -ErrorAction Stop; $script=Join-Path $kit 'NPI_Migrate.bat'; if ($env:NPI_MODE -eq 'rollback') { & $script --rollback } elseif ($env:NPI_MODE -eq 'check') { & $script --check } else { & $script }; exit $LASTEXITCODE"
if errorlevel 1 goto failed
exit /b 0
:usage
echo Usage: Update_NPI_1.1.32.bat [--check ^| --rollback]
pause
exit /b 1
:failed
echo Update did not complete. Keep the output and do not retry blindly.
pause
exit /b 1