<#
.SYNOPSIS
  The Tactwell window: runs start.ps1 (setup when needed, then the app) and stays open if it stops, so you can read why.
#>
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

$Root = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot)).TrimEnd('\')
$Status = Join-Path $PSScriptRoot 'last-run.txt'
$utf8 = New-Object Text.UTF8Encoding($false)
try { $Host.UI.RawUI.WindowTitle = "$AppName - close this window to stop it" } catch { }
Set-Location -LiteralPath $Root
[IO.File]::WriteAllText($Status, "running $PID", $utf8)

$code = 1
try {
    $serve = @('--host', $LIVE_NAMES.AppHost, '--port', [string]$LIVE_NAMES.AppPort)
    & (Join-Path $Root 'start.ps1') @serve
    $last = Get-Variable -Name LASTEXITCODE -Scope Global -ErrorAction SilentlyContinue
    if ($last -and ($null -ne $last.Value)) { $code = [int]$last.Value }
} catch {
    Write-Host "$_" -ForegroundColor Red
}
[IO.File]::WriteAllText($Status, "exited $code", $utf8)
Write-Host ''
Write-Host "$AppName stopped (code $code)." -ForegroundColor Yellow
[void](Read-Host 'Press Enter to close this window')
