@echo off
rem Removes Tactwell's setup from this folder. Your settings and data stay unless you ask.
rem Extra words are passed on:  "Uninstall Tactwell.cmd" -DryRun   or   "Uninstall Tactwell.cmd" -DeleteEverything
rem -DeleteEverything removes this folder, this file too, and cmd reads a batch file again as it ends: from a removed
rem file it says "The system cannot find the path specified." and exits 1. So this file hands over to a copy of
rem itself in %TEMP% (with no "call", control never comes back here), and the copy runs uninstall.ps1, waits for a
rem key so the message can be read, and exits with uninstall.ps1's code.
if defined TACTWELL_UNINSTALL_FROM goto run
if not exist "%~dp0uninstall.ps1" (echo uninstall.ps1 is not next to this file. & pause & exit /b 2)
copy /y "%~f0" "%TEMP%\Tactwell-uninstall.cmd" >nul || (echo Could not copy this file to %TEMP%. & pause & exit /b 2)
set "TACTWELL_UNINSTALL_FROM=%~dp0"
"%TEMP%\Tactwell-uninstall.cmd" %*

:run
cd /d "%TEMP%"
setlocal
set "FROM=%TACTWELL_UNINSTALL_FROM%"
set "TACTWELL_UNINSTALL_FROM="
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%FROM%uninstall.ps1" %*
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
