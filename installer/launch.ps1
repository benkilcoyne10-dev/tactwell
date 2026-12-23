<#
.SYNOPSIS
  Starts Tactwell if it isn't running, then opens it in your browser. The Start menu shortcut runs this.
  -AtSignIn (the Startup folder shortcut Install adds when asked): starts it, and opens no browser window.
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$FromInstaller,
    [switch]$AtSignIn,      # from the Startup folder: start it, open nothing
    [int]$WaitMinutes = 30,
    [string]$AppRoot   # set when this runs from a copy in %TEMP% to install an update
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

$Root = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot)).TrimEnd('\')
if ($AppRoot) { $Root = [IO.Path]::GetFullPath($AppRoot).TrimEnd('\') }
$Installer = Join-Path $Root 'installer'
$Status = Join-Path $Installer 'last-run.txt'
$BundledPy = Get-BundledPython $Root
$Updates = Join-Path $Root 'data\updates'
$Server = Join-Path $Installer 'run-server.ps1'
if ($BundledPy) { $Server = Join-Path $Installer 'run-bundled.ps1' }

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
    if ($m.Success) {
        # Closing the window leaves this line behind, and Windows gives its id to another program later: only one that
        # was already running when the line was written is the window (3 seconds: how coarse a file time can be)
        $p = Get-Process -Id ([int]$m.Groups[1].Value) -ErrorAction SilentlyContinue
        $since = if ($p) { $p.StartTime }
        return [bool]($since -and $since -le $item.LastWriteTime.AddSeconds(3))
    }
    return $false
}

function Open-App {
    if ($AtSignIn) { return }
    $null = Open-Page $AppUrl "$AppName is at"
}

function Start-AppWindow {
    Invoke-Change "start $AppName in its own window (it sets up what's missing, if anything, then starts the app)" {
        [IO.File]::WriteAllText($Status, 'starting', (New-Object Text.UTF8Encoding($false)))
        Start-Process -FilePath $PsExe -ArgumentList $serverArgs -WorkingDirectory $Root -WindowStyle Minimized | Out-Null
    }
}

# 'up' once the app answers (after an update: once that version wrote data\updates\ok-<version>), else 'exited'
# or 'timeout'.
function Wait-AppReady([string]$OkFile) {
    $deadline = (Get-Date).AddMinutes($WaitMinutes)
    $lastNote = Get-Date
    while ((Get-Date) -lt $deadline) {
        if ($OkFile) {
            if (Test-Path -LiteralPath $OkFile) { return 'up' }
        } elseif (Test-AppRunning) {
            return 'up'
        }
        $state = ''
        if (Test-Path -LiteralPath $Status) { $state = [IO.File]::ReadAllText($Status).Trim() }
        if ($state -like 'exited*') { return 'exited' }
        if ($FromInstaller -and ((Get-Date) - $lastNote).TotalSeconds -ge 30) {
            Say '  still setting up...'
            $lastNote = Get-Date
        }
        Start-Sleep -Seconds 2
    }
    return 'timeout'
}

# cut short just before the agreement was carried over: the restore below brings it back
if (-not $DryRun -and (Test-TermsMissing $Root) -and -not (Test-RestoreNeeded $Root)) {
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
$applied = $null
if (Test-StartUnderWay) {
    Say "$AppName is already starting; waiting for it."
} else {
    if (-not $DryRun) { Clear-UpdateTrash $Root }   # what an earlier update couldn't delete
    if (-not $DryRun -and ((Test-RestoreNeeded $Root) -or ($BundledPy -and (Test-UpdateWanted $Root)))) {
        if (-not $AppRoot) {
            # run again from a copy outside the app folder, so the installer folder can be replaced
            $tmp = Join-Path $env:TEMP ($AppName + '-update-' + $PID)
            [void](New-Item -ItemType Directory -Force -Path $tmp)
            Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'launch.ps1'), (Join-Path $PSScriptRoot 'common.ps1') -Destination $tmp -Force
            Set-Location -LiteralPath $tmp
            $again = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $tmp 'launch.ps1'), '-AppRoot', $Root,
                       '-WaitMinutes', [string]$WaitMinutes)
            if ($FromInstaller) { $again += '-FromInstaller' }
            if ($AtSignIn) { $again += '-AtSignIn' }
            & $PsExe @again
            $code = $LASTEXITCODE
            Set-Location -LiteralPath $Root
            Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
            exit $code
        }
        if (Test-RestoreNeeded $Root) {
            Stop-AppProcesses $Root
            if (-not (Restore-AppFiles $Root)) {
                Stop-Launch "Some $AppName files are still in use. Restart the PC, then start $AppName again."
            }
            Say "The files from before the last update are back."
            $BundledPy = Get-BundledPython $Root
            if ($BundledPy) { $Server = Join-Path $Installer 'run-bundled.ps1' }
            $serverArgs = '-NoProfile -ExecutionPolicy Bypass -File "' + $Server + '"'
        }
        if ($BundledPy -and (Test-UpdateWanted $Root)) { try {
            Say "Installing the $AppName update..."
            $applied = Install-StagedUpdate $Root $BundledPy
            $BundledPy = Get-BundledPython $Root
        } catch {
            if ($UpdateWaits) { Say "The $AppName update waits, so $AppName starts as it was: $_" }
            else {
                Say "The update wasn't installed and will be skipped, so $AppName starts as it was: $_"
                Skip-StagedUpdate $Root
            }
            if (Test-RestoreNeeded $Root) {
                Stop-Launch "The update couldn't finish and some files are still in use. Restart the PC, then start $AppName again."
            }
        } }
    }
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

    Start-AppWindow
}
if ($DryRun) { exit 0 }

if ($FromInstaller) {
    Say ''
    Say "Starting $AppName. The first time, setup can take a while; you can watch it in the $AppName window on the taskbar."
}
$okFile = $null
if ($applied) { $okFile = Join-Path $Updates ('ok-' + $applied) }
$result = Wait-AppReady $okFile
if ($applied -and $result -ne 'up') {
    if (-not (Undo-StagedUpdate $Root $applied)) {
        # part old, part new: not started. can-undo and previous\ are kept, so the next start puts the rest back.
        Stop-Launch "$AppName $applied didn't start, and some files are still in use. Restart the PC, then start $AppName again."
    }
    Say "$AppName $applied didn't start, so the version you had is back; that update will be skipped."
    $applied = $null
    Start-AppWindow
    $result = Wait-AppReady $null
}
if ($result -eq 'up') {
    if ($applied) {
        Remove-UpdateFiles $Root $applied
        Say "$AppName $applied is installed."
    }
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
if ($result -eq 'exited') {
    Stop-Launch "$AppName stopped before it was ready. The $AppName window on the taskbar shows what went wrong."
}
Stop-Launch "$AppName wasn't ready after $WaitMinutes minutes. The $AppName window on the taskbar shows how far it got."
