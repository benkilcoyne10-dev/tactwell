<#
.SYNOPSIS
  Starts Tactwell if it isn't running, then opens it in your browser. The Start menu shortcut runs this.
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$FromInstaller,
    [int]$WaitMinutes = 30
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

$Root = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot)).TrimEnd('\')
$Status = Join-Path $PSScriptRoot 'last-run.txt'
$BundledPy = Get-BundledPython $Root
$Server = Join-Path $PSScriptRoot 'run-server.ps1'
if ($BundledPy) { $Server = Join-Path $PSScriptRoot 'run-bundled.ps1' }

# From the Start menu this window is minimized, so a problem is shown in a small message box as well.
function Stop-Launch([string]$Text) {
    if (-not ($FromInstaller -or $DryRun)) {
        try { [void](New-Object -ComObject WScript.Shell).Popup($Text, 0, $AppName, 48) } catch { }
    }
    Fail $Text
}

# A start already under way (the shortcut clicked twice, or the first setup still running) is waited for,
# not started again.
function Test-StartUnderWay {
    if (-not (Test-Path -LiteralPath $Status)) { return $false }
    $item = Get-Item -LiteralPath $Status
    $text = [IO.File]::ReadAllText($Status).Trim()
    if ($text -eq 'starting') { return (((Get-Date) - $item.LastWriteTime).TotalMinutes -lt 2) }
    $m = [regex]::Match($text, '^running (\d+)$')
    if ($m.Success) { return [bool](Get-Process -Id ([int]$m.Groups[1].Value) -ErrorAction SilentlyContinue) }
    return $false
}

function Open-App {
    Invoke-Change "open $AppUrl in your browser" { Start-Process $AppUrl }
}

if (-not $DryRun -and (Test-TermsMissing $Root)) {
    Stop-Launch "Double-click Install $AppName.cmd first: it asks you to agree to the terms."
}
if (Test-AppRunning) {
    Say "$AppName is running. Opening $AppUrl"
    Open-App
    exit 0
}
if (Test-PortBusy) {
    Stop-Launch "Another program on this PC is using port $($LIVE_NAMES.AppPort), which $AppName needs. Close it and try again."
}

if (-not $BundledPy) {
    $python = Get-PythonPlan
    if ($python.Ready) { Use-PythonTag $python }
}

$serverArgs = '-NoProfile -ExecutionPolicy Bypass -File "' + $Server + '"'
if (Test-StartUnderWay) {
    Say "$AppName is already starting; waiting for it."
} else {
    # start.ps1 skips the package install while .venv\.installed is there, even if that install failed last time.
    # If the app's own health check can't run, the marker is renamed (not deleted) so start.ps1 installs again.
    $venvPy = Join-Path $Root '.venv\Scripts\python.exe'
    $marker = Join-Path $Root '.venv\.installed'
    if ((-not $BundledPy) -and (Test-Path -LiteralPath $marker) -and (Test-Path -LiteralPath $venvPy)) {
        $doctor = Get-ProgramOutput $venvPy @('-m', $LIVE_NAMES.Module, 'doctor')
        if ($doctor.Code -ne 0) {
            $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
            Say 'The last setup looks unfinished, so the Python packages will be installed again.'
            Invoke-Change 'rename .venv\.installed so start.ps1 installs the packages again' {
                Rename-Item -LiteralPath $marker -NewName ('.installed.unfinished-' + $stamp)
            }
        }
    }

    Invoke-Change "start $AppName in its own window (it sets up what's missing, if anything, then starts the app)" {
        [IO.File]::WriteAllText($Status, 'starting', (New-Object Text.UTF8Encoding($false)))
        Start-Process -FilePath $PsExe -ArgumentList $serverArgs -WorkingDirectory $Root -WindowStyle Minimized | Out-Null
    }
}
if ($DryRun) { exit 0 }

if ($FromInstaller) {
    Say ''
    Say "Starting $AppName. The first time, setup can take a while; you can watch it in the $AppName window on the taskbar."
}
$deadline = (Get-Date).AddMinutes($WaitMinutes)
$lastNote = Get-Date
while ((Get-Date) -lt $deadline) {
    if (Test-AppRunning) {
        Say "$AppName is running. Opening $AppUrl"
        Open-App
        if ($FromInstaller) {
            Say ''
            Say "Next time, open the Start menu and click $AppName."
            Say "To stop it, close the $AppName window on the taskbar."
            Say "To remove it later, double-click Uninstall $AppName.cmd in the installer folder. Your settings and data stay unless you ask."
        }
        exit 0
    }
    $state = ''
    if (Test-Path -LiteralPath $Status) { $state = [IO.File]::ReadAllText($Status).Trim() }
    if ($state -like 'exited*') {
        Stop-Launch "$AppName stopped before it was ready. The $AppName window on the taskbar shows what went wrong."
    }
    if ($FromInstaller -and ((Get-Date) - $lastNote).TotalSeconds -ge 30) {
        Say '  still setting up...'
        $lastNote = Get-Date
    }
    Start-Sleep -Seconds 2
}
Stop-Launch "$AppName wasn't ready after $WaitMinutes minutes. The $AppName window on the taskbar shows how far it got."
