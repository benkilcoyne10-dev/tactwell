@echo off
rem Starts Tactwell and opens it in your browser, like the Start menu shortcut does.
setlocal
rem Run from the app folder, so an update can replace the installer folder.
cd /d "%~dp0.."
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0launch.ps1" %*
if errorlevel 1 pause
