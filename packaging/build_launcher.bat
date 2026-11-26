@echo off
setlocal
cd /d "%~dp0.."

set /p "NPI_RELEASE_URL=Enter the LAN URL users will use (e.g. http://10.240.53.133:9172): "
if not defined NPI_RELEASE_URL (
    echo A LAN URL is required to build a client release.
    pause
    exit /b 1
)

powershell -NoProfile -Command "$uri = $null; if (-not [Uri]::TryCreate($env:NPI_RELEASE_URL.Trim(), [UriKind]::Absolute, [ref]$uri) -or $uri.Scheme -notin @('http','https') -or -not $uri.Host -or $uri.UserInfo -or $uri.Query -or $uri.Fragment) { exit 1 }"
if errorlevel 1 (
    echo Enter a valid HTTP or HTTPS URL without credentials, query, or fragment.
    pause
    exit /b 1
)

if exist ".venv\Scripts\python.exe" (
    set "NPI_PYTHON=.venv\Scripts\python.exe"
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo Python is required to build the Windows desktop launcher.
        pause
        exit /b 1
    )
    set "NPI_PYTHON=python"
)

call "%NPI_PYTHON%" -m pip install -r packaging\launcher-requirements.txt
if errorlevel 1 (
    echo Could not install the launcher build dependencies.
    pause
    exit /b 1
)

if not exist "release" mkdir "release"
call "%NPI_PYTHON%" -m PyInstaller --noconfirm --clean --distpath "release\pyinstaller" --workpath "release\build" "packaging\NPI Data Collection.spec"
if errorlevel 1 (
    echo PyInstaller build failed.
    pause
    exit /b 1
)

if exist "release\NPI_App" rmdir /S /Q "release\NPI_App"
mkdir "release\NPI_App"
xcopy "release\pyinstaller\NPI Data Collection\*" "release\NPI_App\" /E /I /Y /Q >nul
if errorlevel 1 (
    echo Could not stage the built client bundle.
    pause
    exit /b 1
)

powershell -NoProfile -Command "$url = $env:NPI_RELEASE_URL.Trim().TrimEnd('/'); Set-Content -LiteralPath 'release\NPI_App\NPI_URL.txt' -Value $url -Encoding UTF8"
if errorlevel 1 (
    echo Could not write the client URL configuration.
    pause
    exit /b 1
)

powershell -NoProfile -Command "Compress-Archive -Path 'release\NPI_App\*' -DestinationPath 'NPI_App.zip' -Force"
if errorlevel 1 (
    echo Could not create NPI_App.zip; the staged files in release\NPI_App\ are still available.
    pause
    exit /b 1
)

echo.
echo Build complete:
echo   NPI_App.zip - client release; extract the full archive so _internal\ stays beside NPI Data Collection.exe and NPI_URL.txt
echo   release\NPI_App\ - staged onedir client bundle (NPI Data Collection.exe, _internal\, and NPI_URL.txt)
echo The client uses Microsoft Edge WebView2 and the configured URL.
echo WARNING: HTTP sends credentials and session cookies without encryption.
pause
