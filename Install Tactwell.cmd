@echo off
rem Double-click to set up and open Tactwell, for your user only. No admin needed.
rem Runs installer\install.ps1 with Windows PowerShell. "-ExecutionPolicy Bypass" is for this one run only and changes no setting on your PC.
rem Extra words are passed on, for example:  "Install Tactwell.cmd" -DryRun
setlocal
cd /d "%~dp0"
if not exist "%~dp0installer\install.ps1" (echo The installer folder is not next to this file. Extract the whole zip first: right-click it, choose Extract All, then double-click this file in the extracted folder. & pause & exit /b 2)
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" (echo Windows PowerShell was not found on this PC. & pause & exit /b 2)
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\install.ps1" %*
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (echo Done.) else (echo Stopped. Read the message above.)
pause
exit /b %RC%
