@echo off
setlocal
cd /d "%~dp0.."

set "POWERSHELL_EXE=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
set "NPI_RAW_URL=%~1"
if not defined NPI_RAW_URL set "NPI_RAW_URL=http://vnbh01ws0004:9172"
set "NPI_VALID_URL="

for /f "usebackq delims=" %%I in (`call "%POWERSHELL_EXE%" -NoProfile -Command "$raw = $env:NPI_RAW_URL.Trim(); $uri = $null; if (-not $raw -or $raw -notmatch '^https?://[A-Za-z0-9._:\-\[\]]+(/[A-Za-z0-9._~/-]*)?$' -or -not [Uri]::TryCreate($raw, [UriKind]::Absolute, [ref]$uri) -or $uri.Scheme -notin @('http','https') -or -not $uri.Host -or $uri.UserInfo -or $uri.Query -or $uri.Fragment -or $uri.Port -lt 1 -or $uri.Port -gt 65535) { exit 1 }; [Console]::WriteLine($raw.TrimEnd('/'))"`) do set "NPI_VALID_URL=%%I"
if not defined NPI_VALID_URL (
    echo Enter a valid http:// or https:// URL without credentials, query, fragment, or spaces.
    exit /b 1
)

set "CSC_EXE=%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC_EXE%" set "CSC_EXE=%SystemRoot%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%CSC_EXE%" (
    echo Could not find .NET Framework 4.0 csc.exe compiler.
    exit /b 1
)

if not exist "release" mkdir "release"
set "NPI_TEMP_CS=%TEMP%\npi_launcher_defaults_%RANDOM%_%RANDOM%.cs"
call "%POWERSHELL_EXE%" -NoProfile -Command "$code = 'namespace NpiDesktopLauncher { internal static partial class LauncherDefaults { static partial void OverrideDefaultUrl(ref string url) { url = \"' + $env:NPI_VALID_URL + '\"; } } }'; [System.IO.File]::WriteAllText($env:NPI_TEMP_CS, $code, (New-Object System.Text.UTF8Encoding($false)))"
if errorlevel 1 (
    echo Failed to generate temporary launcher defaults source.
    exit /b 1
)

"%CSC_EXE%" /nologo /target:winexe /optimize+ /win32icon:"npi_app.ico" /r:System.dll /r:System.Windows.Forms.dll /r:System.Drawing.dll /out:"release\NPI Data Collection.exe" "packaging\desktop_launcher.cs" "%NPI_TEMP_CS%"
set "CSC_EXIT=%ERRORLEVEL%"
if exist "%NPI_TEMP_CS%" del /F /Q "%NPI_TEMP_CS%" >nul 2>&1
if not "%CSC_EXIT%"=="0" (
    echo Compilation failed with exit code %CSC_EXIT%.
    exit /b %CSC_EXIT%
)

copy /Y "release\NPI Data Collection.exe" "NPI Data Collection.exe" >nul
if errorlevel 1 (
    echo Failed to copy compiled executable to workspace root.
    exit /b 1
)

for %%F in ("NPI Data Collection.exe") do set "EXE_BYTES=%%~zF"
echo Built standalone desktop launcher:
echo   NPI Data Collection.exe ^(%EXE_BYTES% bytes^)
echo   release\NPI Data Collection.exe ^(%EXE_BYTES% bytes^)
echo   Default URL: %NPI_VALID_URL%
exit /b 0
