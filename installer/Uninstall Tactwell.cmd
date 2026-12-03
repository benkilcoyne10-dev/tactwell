@echo off
rem Removes Tactwell's setup from this folder. Your settings and data stay unless you ask.
rem Extra words are passed on:  "Uninstall Tactwell.cmd" -DryRun   or   "Uninstall Tactwell.cmd" -DeleteEverything
rem The last line leaves this folder first and does the rest on one line, because the folder may be removed.
setlocal
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%~dp0uninstall.ps1" (echo uninstall.ps1 is not next to this file. & pause & exit /b 2)
cd /d "%TEMP%" & "%PS%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0uninstall.ps1" %* & pause & exit /b
