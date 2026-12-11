<#
.SYNOPSIS
  The Tactwell window for a one-zip release: starts the app with the Python that came in this folder and stays open
  if it stops, so you can read why. No setup step: nothing is installed or downloaded here. Once per version it opens
  Install -Missing in its own window when parts this version can set up are missing (Install asks before each).
#>
$ErrorActionPreference = 'Stop'
$DryRun = $false          # Invoke-Change reads it; this window always does the work
. (Join-Path $PSScriptRoot 'common.ps1')

$Root = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot)).TrimEnd('\')
$Status = Join-Path $PSScriptRoot 'last-run.txt'
$utf8 = New-Object Text.UTF8Encoding($false)
try { $Host.UI.RawUI.WindowTitle = "$AppName - close this window to stop it" } catch { }
Set-Location -LiteralPath $Root
[IO.File]::WriteAllText($Status, "running $PID", $utf8)

$code = 1
try {
    $py = Get-BundledPython $Root
    if (-not $py) { throw "The Python that should be in $RuntimePython is missing. Download the zip again and extract all of it." }
    if (Test-TermsMissing $Root) { throw "Double-click Install $AppName.cmd first: it asks you to agree to the terms." }
    $envFile = Join-Path $Root '.env'
    if (-not (Test-Path -LiteralPath $envFile)) {
        Invoke-Change 'make your .env settings file from .env.example' {
            Copy-Item -LiteralPath (Join-Path $Root '.env.example') -Destination $envFile
        }
        Write-Host 'Made your .env settings file from .env.example.'
    }
    $env:PYTHONNOUSERSITE = '1'          # only the packages in this folder, never ones from elsewhere on the PC
    # Once per version (after an update, say from 0.1.4): when parts this version can set up are missing and were never
    # turned down, Install opens in its own window and lists them. It asks before each one; closing it changes nothing.
    try {
        $version = Get-AppVersion $Root
        $offeredFile = Join-Path (Split-Path -Parent (Get-SkippedPartsFile $Root)) 'setup-offered.txt'
        $offered = ''
        if (Test-Path -LiteralPath $offeredFile) { $offered = [IO.File]::ReadAllText($offeredFile).Trim() }
        if ($version -and $offered -ne $version) {
            [void](New-Item -ItemType Directory -Force -Path (Split-Path -Parent $offeredFile))
            [IO.File]::WriteAllText($offeredFile, $version, $utf8)
            $skipped = @(Get-SkippedParts $Root)
            $launch = Join-Path $PSScriptRoot 'launch.ps1'
            $todo = @($PartOrder | Where-Object { $_ -ne 'phone' -and $skipped -notcontains $_ -and
                                                  (Get-PartState $Root $_ $launch) -eq 'missing' })
            # -AllowAdmin: an account with UAC off runs everything as administrator, and this offer would close at
            # once, unseen. Install's own admin refusal is about the first install, which this is not.
            if ($todo.Count -gt 0) {
                Write-Host "This version can set up more: $(($todo | ForEach-Object { $PartNames[$_] }) -join ', '). Opening Install to ask."
                Start-Process -FilePath $PsExe -WorkingDirectory $Root -ArgumentList (
                    '-NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $PSScriptRoot 'install.ps1') + '" -Missing -AllowAdmin')
            }
        }
    } catch {
        Write-Host "Couldn't check for parts to set up ($_). Starting anyway." -ForegroundColor Yellow
    }
    & $py -m $LIVE_NAMES.Module doctor
    if ($LASTEXITCODE -ne 0) { Write-Host "The health check reported a problem (code $LASTEXITCODE); starting anyway." -ForegroundColor Yellow }
    & $py -m $LIVE_NAMES.Module serve --host $LIVE_NAMES.AppHost --port ([string]$LIVE_NAMES.AppPort)
    $code = $LASTEXITCODE
} catch {
    Write-Host "$_" -ForegroundColor Red
}
[IO.File]::WriteAllText($Status, "exited $code", $utf8)
if ($code -eq 3) { exit 0 }   # stopped to install an update: launch.ps1 starts it again in a new window
Write-Host ''
Write-Host "$AppName stopped (code $code)." -ForegroundColor Yellow
[void](Read-Host 'Press Enter to close this window')
