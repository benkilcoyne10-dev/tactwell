<#
.SYNOPSIS
  The Tactwell window for a one-zip release: starts the app with the Python that came in this folder and stays open
  if it stops, so you can read why. No setup step: nothing is installed or downloaded, and no "done" marker is kept.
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
