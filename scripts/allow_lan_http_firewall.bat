@echo off
setlocal

set "NET_EXE=%SystemRoot%\System32\net.exe"
set "NETSH_EXE=%SystemRoot%\System32\netsh.exe"

"%NET_EXE%" session >nul 2>nul
if errorlevel 1 (
    echo Right-click this file and choose "Run as administrator".
    pause
    exit /b 1
)

"%NETSH_EXE%" advfirewall firewall delete rule name="NPI Data Collection LAN HTTP" >nul 2>nul
"%NETSH_EXE%" advfirewall firewall add rule name="NPI Data Collection LAN HTTP" dir=in action=allow protocol=TCP localport=9172 profile=private remoteip=localsubnet edge=no
if errorlevel 1 (
    echo Could not add the private-LAN firewall rule.
    pause
    exit /b 1
)

echo Added a TCP 9172 rule limited to the Private firewall profile and local subnet.
echo To remove it later, run:
echo netsh advfirewall firewall delete rule name="NPI Data Collection LAN HTTP"
pause
