@echo off
net session >nul 2>nul
if errorlevel 1 (
    echo Right-click this file and choose "Run as administrator".
    pause
    exit /b 1
)

netsh advfirewall firewall add rule name="NPI Data Collection LAN HTTP" dir=in action=allow protocol=TCP localport=9172 profile=private remoteip=localsubnet
if errorlevel 1 (
    echo Could not add the private-LAN firewall rule.
    pause
    exit /b 1
)

echo Added a TCP 9172 rule limited to the Private firewall profile and local subnet.
echo To remove it later, run:
echo netsh advfirewall firewall delete rule name="NPI Data Collection LAN HTTP"
pause
