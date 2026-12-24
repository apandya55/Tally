@echo off
rem Double-click to start Tally on Windows. The work is done by start-tally.ps1.
title Tally
if not exist "%~dp0start-tally.ps1" goto unzip
powershell -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-tally.ps1"
if errorlevel 1 pause
exit /b

:unzip
echo Tally is still inside the ZIP file. Right-click the ZIP, choose Extract All,
echo then open the new folder and double-click Start Tally again.
pause
exit /b 1
