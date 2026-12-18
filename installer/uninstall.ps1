<#
.SYNOPSIS
  Removes Tactwell's setup from this folder. Your settings and data stay unless you ask.

.DESCRIPTION
  Started by "Uninstall Tactwell.cmd" in the installer folder. From a Command Prompt:
      "Uninstall Tactwell.cmd" -DryRun            shows what would be removed; removes nothing
      "Uninstall Tactwell.cmd"                    removes the shortcut and what setup made
      "Uninstall Tactwell.cmd" -DeleteEverything  also removes this whole folder, your settings and data too

  Removed by default: the Start menu shortcut and the Startup folder shortcut (each only if it opens this folder), the .venv folder, the dashboard's
  node_modules folder and the installer's own last-run.txt. All of these are made again by the next install.
  Kept: everything else in the folder, including .env, data and config. Python, Node.js, Ollama and Tailscale stay installed;
  remove them in Settings, Apps if you want.
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$DeleteEverything
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

$InstallRoot = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot)).TrimEnd('\')
$ShortcutPath = Join-Path ([Environment]::GetFolderPath('Programs')) 'Tactwell.lnk'
$Launch = Join-Path $PSScriptRoot 'launch.ps1'

Say ''
Say "Removing $AppName's setup from $InstallRoot"
if ($DryRun) { Say 'Dry run: nothing will be removed.' }
Say ''

# ---- 1. Is this our folder, and is the app stopped? ---------------------------------------------------------------

foreach ($need in @('start.ps1', 'pyproject.toml', 'installer\install.ps1')) {
    if (-not (Test-Path -LiteralPath (Join-Path $InstallRoot $need))) {
        Fail "This doesn't look like a $AppName folder ($need is missing), so nothing was removed."
    }
}
if (Test-AppRunning) {
    Fail "$AppName is running. Close the $AppName window on the taskbar first, then run this again. Nothing was removed."
}

function Test-HasLink([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { return $true }
    $link = Get-ChildItem -LiteralPath $Path -Recurse -Force -Attributes ReparsePoint -ErrorAction SilentlyContinue |
        Select-Object -First 1
    return [bool]$link
}

# Removes one folder inside this folder. A folder holding a link or junction is left alone, because removing it
# could reach files somewhere else.
function Remove-Generated([string]$Relative) {
    $target = Join-Path $InstallRoot $Relative
    if (-not (Test-Path -LiteralPath $target)) { return }
    if (Test-HasLink $target) {
        Say "Left $target alone: it holds a link to somewhere else. Remove it yourself if you're sure."
        return
    }
    Invoke-Change "remove $target" {
        try {
            Remove-Item -LiteralPath $target -Recurse -Force
            Say "Removed $target"
        } catch {
            Say "Couldn't remove all of $target ($($_.Exception.Message)). You can delete it yourself."
        }
    }
}

# ---- 2. The shortcut, only if it opens this folder ---------------------------------------------------------------

$lnkArgs = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Minimized -File "' + $Launch + '"'
if (Test-Path -LiteralPath $ShortcutPath) {
    $current = (New-Object -ComObject WScript.Shell).CreateShortcut($ShortcutPath).Arguments
    if ($current -eq $lnkArgs) {
        Invoke-Change "remove the Start menu shortcut $ShortcutPath" {
            Remove-Item -LiteralPath $ShortcutPath -Force
            Say 'Removed the Start menu shortcut.'
        }
    } else {
        Say "Left the Start menu shortcut alone: it opens another $AppName folder."
    }
}

if (Test-Path -LiteralPath $StartupPath) {
    $current = (New-Object -ComObject WScript.Shell).CreateShortcut($StartupPath).Arguments
    if ($current -eq (Get-StartupArgs $Launch)) {
        Invoke-Change "remove the Startup shortcut $StartupPath ($AppName no longer starts at sign-in)" {
            Remove-Item -LiteralPath $StartupPath -Force
            Say 'Removed the Startup shortcut.'
        }
    } else {
        Say "Left the Startup shortcut alone: it opens another $AppName folder."
    }
}

# ---- 3. What setup made ------------------------------------------------------------------------------------------

Remove-Generated '.venv'
Remove-Generated (Join-Path $LIVE_NAMES.DashboardDir 'node_modules')
Remove-Generated 'data\beside-window'  # the hotkey window's browser cache (basil/companion); no data of yours
$lastRun = Join-Path $InstallRoot 'installer\last-run.txt'
if (Test-Path -LiteralPath $lastRun) {
    Invoke-Change "remove $lastRun" { Remove-Item -LiteralPath $lastRun -Force }
}

# ---- 4. Everything, only when asked --------------------------------------------------------------------------------

if (-not $DeleteEverything) {
    Say ''
    if ($DryRun) {
        Say 'Dry run finished. Nothing was removed.'
    } else {
        Say "Done. Your settings and data are still in $InstallRoot (.env, data, config)."
    }
    Say "To remove those too, run Uninstall $AppName.cmd -DeleteEverything, or delete the folder yourself."
    if (-not (Get-BundledPython $InstallRoot)) {   # a one-zip install put no Python or Node.js on the PC
        Say 'If you installed Python or Node.js for this, they stay; remove them in Settings, Apps if you want.'
    }
    Say 'If you installed Tailscale for phone access, it stays; remove it in Settings, Apps if you want.'
    Say "If you set up local chat, Ollama and its models stay too. To free their space, type: ollama rm $FastModel $FastBase"
    Say "(an older version's model too: ollama rm $AppModel $LocalModel)"
    Say "The hands-free mic's wake-word model and the natural voice are in voices\ here; they go with -DeleteEverything."
    exit 0
}

$homeDir = [IO.Path]::GetFullPath($env:USERPROFILE).TrimEnd('\')
$notThese = @($homeDir, (Join-Path $homeDir 'Desktop'), (Join-Path $homeDir 'Documents'),
              (Join-Path $homeDir 'Downloads'), (Join-Path $homeDir 'OneDrive'))
# With OneDrive backup on, the real Desktop and Documents are inside OneDrive (often "OneDrive - Company"),
# so the folders Windows reports are guarded too.
foreach ($known in 'Desktop', 'MyDocuments', 'MyPictures', 'MyMusic', 'MyVideos') {
    $notThese += [Environment]::GetFolderPath($known)
}
$notThese += @($env:OneDrive, $env:OneDriveConsumer, $env:OneDriveCommercial)
$notThese = @($notThese | Where-Object { $_ } | ForEach-Object { [IO.Path]::GetFullPath($_).TrimEnd('\') })
if (($InstallRoot.Length -le 3) -or ($notThese -contains $InstallRoot) -or
        -not $InstallRoot.StartsWith($homeDir + '\', [StringComparison]::OrdinalIgnoreCase)) {
    Fail "I only remove a whole $AppName folder inside your user folder, and not your Desktop, Documents or Downloads itself. Delete $InstallRoot yourself if you're sure."
}
if (Test-HasLink $InstallRoot) {
    Fail "$InstallRoot holds a link to somewhere else, so I won't remove it. Delete it yourself if you're sure."
}
Say ''
Say "This removes the whole folder $InstallRoot, including your settings (.env), your data and everything else in it."
Say 'It cannot be undone.'
if ($DryRun) {
    Say "  Dry run, would ask you to type yes, then remove $InstallRoot"
    Say 'Dry run finished. Nothing was removed.'
    exit 0
}
if ((Read-Host 'Type yes to remove it all, anything else keeps it').Trim() -ne 'yes') {
    Say "Kept $InstallRoot."
    exit 0
}
Set-Location -LiteralPath ([IO.Path]::GetTempPath())
Invoke-Change "remove $InstallRoot" {
    try {
        Remove-Item -LiteralPath $InstallRoot -Recurse -Force
        Say "Removed $InstallRoot. $AppName is gone."
    } catch {
        Say "Couldn't remove all of $InstallRoot ($($_.Exception.Message)). You can delete what's left yourself."
        exit 1
    }
}
exit 0
