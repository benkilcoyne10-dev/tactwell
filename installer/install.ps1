<#
.SYNOPSIS
  One-click setup for Tactwell, for your user only. No admin.

.DESCRIPTION
  Started by "Install Tactwell.cmd" in the extracted release folder. In a one-zip release it uses the Python that
  came in the folder, so nothing is installed for the app itself; otherwise it checks Python and Node.js. It offers free
  local chat with Ollama, asks before anything is installed or downloaded, adds a Start menu shortcut and opens Tactwell.
  The app stays in the folder you extracted, so keep that folder.

  From a Command Prompt in that folder:
      "Install Tactwell.cmd" -DryRun      every check and step is shown; nothing is changed or installed
      "Install Tactwell.cmd" -AcceptTerms  one-zip release: you agree to END-USER-TERMS.txt without being asked

  Safe to run again: it finds what is already done and opens Tactwell.
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$Yes,          # skips "Press Enter to go on" only; never skips a question about installing anything
    [switch]$NoLaunch,     # set up and add the shortcut, but don't start it
    [switch]$AcceptTerms,  # agrees to END-USER-TERMS.txt; -Yes does not
    [switch]$AllowAdmin    # for a full test in Windows Sandbox, which runs everything as administrator
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

$Root = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot)).TrimEnd('\')
$Dash = Join-Path $Root $LIVE_NAMES.DashboardDir
$ShortcutPath = Join-Path ([Environment]::GetFolderPath('Programs')) 'Tactwell.lnk'
$Launch = Join-Path $PSScriptRoot 'launch.ps1'

Say ''
Say "Setting up $AppName for your user only. Nothing here needs an administrator."
if ($DryRun) { Say 'Dry run: every step is shown and nothing is changed or installed.' }
Say ''

# ---- 1. Checks that change nothing ------------------------------------------------------------------------------

if ($PSVersionTable.PSVersion.Major -lt 5) { Fail 'This needs Windows PowerShell 5.1, which comes with Windows 10 and 11.' }

$me = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if ($me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) -and -not ($DryRun -or $AllowAdmin)) {
    Fail "Please double-click Install $AppName.cmd normally, not with Run as administrator. $AppName installs for your user only."
}

$missing = @('start.ps1', 'pyproject.toml', '.env.example', $LIVE_NAMES.Module, $LIVE_NAMES.DashboardDir) |
    Where-Object { -not (Test-Path -LiteralPath (Join-Path $Root $_)) }
if ($missing) {
    Fail ("This folder is missing: $($missing -join ', '). Extract the whole zip first (right-click it, then Extract All), " +
          "then double-click Install $AppName.cmd in the extracted folder.")
}
if ($Root -match '[\[\]]') {
    Fail "The folder path has a [ or ] in it, which the start script can't handle. Move the folder somewhere else, for example $env:USERPROFILE\$AppName, and run this again."
}
if ($env:TEMP -and $Root.StartsWith([IO.Path]::GetFullPath($env:TEMP).TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
    Fail "This looks like a temporary folder, which Windows can empty. Extract the zip to a folder you'll keep, for example $env:USERPROFILE\$AppName, and run it from there."
}
if ($Root -match '\\OneDrive') {
    Say "Note: this folder is synced by OneDrive, so your $AppName settings file would be copied to the cloud too."
}
if ($Root.Length -gt 150) {
    Say 'Note: this folder path is long. If building the dashboard fails, move the folder somewhere with a shorter path.'
}
Say "Folder: $Root"

if (Test-AppRunning) {
    Say "$AppName is already running."
    $already = $true
} elseif (Test-PortBusy) {
    Fail "Another program on this PC is already using port $($LIVE_NAMES.AppPort), which $AppName needs. Close that program and run this again."
} else {
    $already = $false
}

# ---- 2. Python and Node.js: say what's missing, ask before installing ------------------------------------------
# A one-zip release carries its own Python and a built dashboard, so this whole step is skipped.

$BundledPy = Get-BundledPython $Root
if ($BundledPy) {
    Say ''
    Say "This release carries its own Python and a built dashboard, so nothing is installed or downloaded for $AppName itself."
    Say 'Checking the files in this folder against the release list...'
    $problems = Get-BundledProblems $Root
    if ($problems.Count -gt 0) {
        Fail ("$($problems.Count) file(s) in this folder are missing or don't match the release, for example " +
              "$($problems[0]). Download the zip again from the $AppName release page, extract all of it to a new folder, " +
              'and run Install from there. Nothing was changed.')
    }
    if (-not (Test-Path -LiteralPath (Join-Path $Dash 'dist\index.html'))) {
        Fail "The built dashboard is missing from this folder. Download the zip again and extract all of it. Nothing was changed."
    }
    Say 'All files match.'
    $built = $true

    Say ''
    Get-Content -LiteralPath (Join-Path $PSScriptRoot 'END-USER-TERMS.txt') | ForEach-Object { Say $_ }
    Say ''
    if ($AcceptTerms) {
        Say 'Terms accepted with -AcceptTerms.'
    } elseif ($DryRun) {
        Say '  Dry run, would ask you to agree to these terms.'
    } elseif ("$(Read-Host 'Type agree and press Enter to accept these terms. Anything else stops')".Trim() -ne 'agree') {
        Fail 'Stopped: the terms were not accepted. Nothing was changed.'
    }
    if (-not $DryRun) { [IO.File]::WriteAllText((Join-Path $Root $TermsAccepted), "accepted $(Get-Date -Format s)") }

    # Extracting over an older version replaces its files but keeps the ones this release dropped: remove those
    # (only app files the release list doesn't name; never data, .env or voices).
    if ($already) {
        Say "$AppName is running, so files an older version left behind stay for now. Close it and run this again to remove them."
    } else {
        Invoke-Change 'remove app files an older version left in this folder' {
            $env:PYTHONNOUSERSITE = '1'
            $left = Get-ProgramOutput $BundledPy @('-m', $LIVE_NAMES.Module, 'leftovers', '--remove')
            if ($left.Code -eq 0) { Say $left.Text.Trim() }
            else { Say "Couldn't check for files an older version left behind (code $($left.Code)). Going on." }
        }
    }
}


function Request-Install([string]$What, [string]$WingetId, [string]$Page, [string]$Publisher, [string]$Why) {
    Say ''
    Say $Why
    $winget = Get-Command winget -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($DryRun) {
        Say "  Dry run, would ask: install $What with winget for your user only, open $Page, or stop."
        return $false
    }
    Say 'What would you like to do?'
    if ($winget) { Say "  1  Install $What now with winget, for your user only. winget downloads it from the publisher and checks it." }
    Say "  2  Open the official download page in your browser ($Page). Install it yourself, then run this again."
    Say '  3  Stop here.'
    $answer = (Read-Host 'Type 1, 2 or 3 and press Enter').Trim()
    if ($answer -eq '1' -and $winget) {
        Say "Asking winget to install $What. If winget asks you to agree to its terms, that answer is yours."
        Invoke-Change "winget install $WingetId for your user" {
            & $winget.Source install --id $WingetId --exact --source winget --scope user
            if ($LASTEXITCODE -ne 0) {
                Fail ("winget couldn't install $What for your user only (code $LASTEXITCODE). You can install it from $Page " +
                      'and run this again.')
            }
        }
        Update-PathFromWindows
        return $true
    }
    if ($answer -eq '2') {
        Invoke-Change "open $Page" { Start-Process $Page }
        Fail "When $What is installed, double-click Install $AppName.cmd again."
    }
    Fail 'Stopped. Nothing was changed.'
}

function Assert-Signed([string]$Command, [string]$Publisher, [string]$What) {
    $c = Get-Command $Command -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $c) { Fail "$What was installed, but this window can't find it yet. Close this window and double-click Install $AppName.cmd again." }
    if (-not (Test-Signed $c.Source $Publisher)) {
        Fail "$($c.Source) doesn't carry a valid signature from $Publisher, so I won't use it. Nothing else was changed."
    }
    Say "$What installed and its signature checked."
}

if (-not $BundledPy) {
$python = Get-PythonPlan
if (-not $python.Ready) {
    if (Request-Install 'Python 3.12' 'Python.Python.3.12' $PythonPage 'Python Software Foundation' $python.Why) {
        $python = Get-PythonPlan
        if (-not $python.Ready) { Fail "Python was installed, but this window can't use it yet. Close this window and double-click Install $AppName.cmd again." }
        if (-not (Test-Signed $python.Exe 'Python Software Foundation')) {
            Fail "$($python.Exe) doesn't carry a valid signature from the Python Software Foundation, so I won't use it."
        }
        Say 'Python installed and its signature checked.'
    }
}
if ($python.Ready) {
    Say "Python $($python.Version) found."
    Use-PythonTag $python
}

$venvPy = Join-Path $Root '.venv\Scripts\python.exe'
if (Test-Path -LiteralPath $venvPy) {
    $vv = Get-VersionOf $venvPy @()
    if ($vv.Ok -and $vv.Version -lt $MinPython) {
        Fail "The .venv folder here was made with Python $($vv.Version). Rename that folder (for example to .venv-old), then run this again."
    }
}

$built = Test-Path -LiteralPath (Join-Path $Dash 'dist\index.html')
if ($built) {
    Say 'The dashboard is already built, so Node.js isn''t needed.'
} else {
    $node = Get-NodePlan
    if (-not $node.Ready) {
        if (Request-Install 'Node.js LTS' 'OpenJS.NodeJS.LTS' $NodePage 'OpenJS Foundation' $node.Why) {
            Assert-Signed 'node' 'OpenJS Foundation' 'Node.js'
            $node = Get-NodePlan
            if (-not $node.Ready) { Fail "Node.js was installed, but this window can't use it yet. Close this window and double-click Install $AppName.cmd again." }
        }
    }
    if ($node.Ready) { Say "Node.js $($node.Version) found." }
}
}   # end: not a one-zip release

# ---- 2b. Free local chat with Ollama: say what's missing, ask before installing or downloading -----------------

Say ''
Say "Free local chat: $AppName can chat on this PC with Ollama and the $LocalModel model. No Claude account or key."
Say $LocalNote
$LocalChat = 'not set up'
if (-not (Test-OllamaHostLocal)) {
    Say "Note: OLLAMA_HOST is set to $env:OLLAMA_HOST, so Ollama may be listening beyond this PC. $AppName's local chat only talks to this PC. I'm not changing that setting; it's yours."
}
$ollama = Get-OllamaExe
if (-not $ollama) {
    $winget = Get-Command winget -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($DryRun) {
        Say "  Dry run, would ask: install Ollama with winget for your user only, open $OllamaPage, or skip local chat."
    } else {
        Say 'Ollama, the free program local chat runs on, is not installed.'
        Say 'What would you like to do?'
        if ($winget) { Say '  1  Install Ollama now with winget, for your user only. winget downloads it from Ollama and checks it.' }
        Say "  2  Open Ollama's official download page ($OllamaPage). Install it yourself, then run this again."
        Say "  3  Skip local chat for now. The rest of $AppName still installs; run this again any time."
        $answer = (Read-Host 'Type 1, 2 or 3 and press Enter').Trim()
        if ($answer -eq '1' -and $winget) {
            Say 'Asking winget to install Ollama. If winget asks you to agree to its terms, that answer is yours.'
            Invoke-Change 'winget install Ollama.Ollama for your user' {
                & $winget.Source install --id Ollama.Ollama --exact --source winget --scope user
                if ($LASTEXITCODE -ne 0) {
                    Say "winget couldn't install Ollama for your user only (code $LASTEXITCODE). You can get it from $OllamaPage and run this again."
                }
            }
            Update-PathFromWindows
            $ollama = Get-OllamaExe
        } elseif ($answer -eq '2') {
            Invoke-Change "open $OllamaPage" { Start-Process $OllamaPage }
            Say "When Ollama is installed, double-click Install $AppName.cmd again to finish local chat. Going on with the rest now."
        } else {
            Say 'Skipped local chat for now.'
        }
    }
}
if ($ollama -and -not (Test-Signed $ollama 'Ollama')) {
    Say "$ollama doesn't carry a valid signature from Ollama, so I won't run it. Local chat is skipped; the rest goes on."
    $ollama = $null
}
if ($ollama) {
    Say 'Ollama found and its signature checked.'
    if (-not (Test-OllamaUp)) {
        $ollamaApp = Join-Path (Split-Path -Parent $ollama) 'ollama app.exe'
        if (Test-Path -LiteralPath $ollamaApp) {
            Invoke-Change 'open Ollama (it waits by the clock, for this PC only)' { Start-Process -FilePath $ollamaApp }
            if (-not $DryRun) {
                for ($i = 0; $i -lt 30 -and -not (Test-OllamaUp); $i++) { Start-Sleep -Seconds 1 }
            }
        }
    }
    if ($DryRun -and -not (Test-OllamaUp)) {
        Say "  Dry run, would check for the $LocalModel model once Ollama is open, and ask before downloading it ($LocalModelSize)."
    } elseif (-not (Test-OllamaUp)) {
        Say 'Ollama is installed but not running. Open Ollama from the Start menu, then run this again to finish local chat.'
    } elseif (Test-LocalModel) {
        Say "The $LocalModel model is already on this PC."
        $LocalChat = 'ready'
    } elseif ($DryRun) {
        Say "  Dry run, would ask: download the $LocalModel model ($LocalModelSize) with Ollama?"
    } else {
        Say "Local chat needs the $LocalModel model: a download of $LocalModelSize from Ollama, using that much disk space."
        Say 'Ollama checks every part it downloads against its checksum.'
        if ((Read-Host "Download $LocalModel now? Type yes to download, anything else skips").Trim() -eq 'yes') {
            Invoke-Change "ollama pull $LocalModel" {
                & $ollama pull $LocalModel
                if ($LASTEXITCODE -ne 0) {
                    Say "The download didn't finish (code $LASTEXITCODE). Run this again to try once more."
                }
            }
            if (Test-LocalModel) { $LocalChat = 'ready' }
        } else {
            Say "Skipped the download. To get it later, type: ollama pull $LocalModel"
        }
    }
}

# The app asks Ollama for the model by its own name, so give the downloaded model that name too (no new download).
if ($LocalChat -eq 'ready' -and (Get-ProgramOutput $ollama @('show', $AppModel)).Code -ne 0) {
    Invoke-Change "ollama cp $LocalModel $AppModel (the name $AppName asks Ollama for)" {
        & $ollama cp $LocalModel $AppModel
        if ($LASTEXITCODE -ne 0) {
            Say "Couldn't name the model for $AppName (code $LASTEXITCODE). Run this again to try once more."
            $script:LocalChat = 'not set up'
        }
    }
}

# ---- 3. One question, then start.ps1 does the setup -------------------------------------------------------------

Say ''
Say 'This will:'
if ($BundledPy) {
    Say "  - start $AppName with the Python in this folder. It makes your .env settings file from .env.example;"
    Say '    nothing is downloaded'
} else {
    Say "  - run start.ps1 in this folder. On the first run it makes a .venv folder, installs the app's Python packages"
    Say '    from pypi.org, makes your .env settings file from .env.example'
    if (-not $built) { Say '    and builds the dashboard with npm (packages from npmjs.com)' }
}
Say "  - add a Start menu shortcut called $AppName"
if (-not $NoLaunch) { Say "  - start $AppName and open $AppUrl in your browser" }
Say 'Nothing outside this folder changes apart from that shortcut and anything you chose to install above.'
if (-not ($DryRun -or $Yes -or $already)) {
    [void](Read-Host 'Press Enter to go on, or close this window to stop')
}

# ---- 4. Start menu shortcut -------------------------------------------------------------------------------------

$lnkArgs = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Minimized -File "' + $Launch + '"'
$makeShortcut = $true
if (Test-Path -LiteralPath $ShortcutPath) {
    $shell = New-Object -ComObject WScript.Shell
    $old = $shell.CreateShortcut($ShortcutPath)
    if ($old.Arguments -eq $lnkArgs) {
        Say 'The Start menu shortcut is already there.'
        $makeShortcut = $false
    } elseif ($DryRun) {
        Say "  Dry run, would ask: a $AppName shortcut already opens something else; replace it?"
        $makeShortcut = $false
    } else {
        Say "A Start menu shortcut called $AppName already opens: $($old.Arguments)"
        if ((Read-Host 'Replace it so it opens this folder? Type yes to replace, anything else keeps it').Trim() -ne 'yes') {
            $makeShortcut = $false
            Say 'Kept the old shortcut.'
        }
    }
}
if ($makeShortcut) {
    Invoke-Change "add the Start menu shortcut $ShortcutPath" {
        $shell = New-Object -ComObject WScript.Shell
        $lnk = $shell.CreateShortcut($ShortcutPath)
        $lnk.TargetPath = $PsExe
        $lnk.Arguments = $lnkArgs
        $lnk.WorkingDirectory = $Root
        $lnk.Description = "Start $AppName and open it in your browser"
        $lnk.WindowStyle = 7
        $lnk.Save()
        $check = (New-Object -ComObject WScript.Shell).CreateShortcut($ShortcutPath)
        if ($check.Arguments -ne $lnkArgs) {
            Say "The shortcut didn't keep this folder's name exactly (some letters may not fit). If it doesn't work, use Start $AppName.cmd in the installer folder."
        } else {
            Say "Added the Start menu shortcut $AppName."
        }
    }
}

# ---- 4b. Which chat they'll get, and what a Claude key is ------------------------------------------------------

Say ''
if ($LocalChat -eq 'ready') {
    Say "Chat: free local chat is ready ($LocalModel on this PC)."
} else {
    Say "Chat: local chat isn't set up yet. Run Install $AppName.cmd again any time to set it up."
}
foreach ($line in $ClaudeNote) { Say $line }

# ---- 5. Start it ------------------------------------------------------------------------------------------------

if ($NoLaunch) {
    Say "Done. To start: open the Start menu and click $AppName."
    exit 0
}
& $Launch -DryRun:$DryRun -FromInstaller
$code = $LASTEXITCODE
if ($DryRun) {
    Say ''
    Say 'Dry run finished. Nothing was changed or installed.'
    exit 0
}
exit $code
