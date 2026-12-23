<#
.SYNOPSIS
  One-click setup for Tactwell, for your user only. No admin.

.DESCRIPTION
  Started by "Install Tactwell.cmd" in the extracted release folder. In a one-zip release it uses the Python that
  came in the folder, so nothing is installed for the app itself; otherwise it checks Python and Node.js. Then it lists
  the optional parts (natural voice, hands-free mic, free local chat with Ollama, phone access with Tailscale, start at
  sign-in, pairing your phone), each with what it does and how big it is, sets up the ones you keep, adds a Start menu
  shortcut, opens Tactwell, and ends with a QR code for your phone. Nothing is installed or downloaded unlisted.
  The app stays in the folder you extracted, so keep that folder.

  From a Command Prompt in that folder:
      "Install Tactwell.cmd" -DryRun      every check and step is shown; nothing is changed or installed
      "Install Tactwell.cmd" -AcceptTerms  one-zip release: you agree to END-USER-TERMS.txt without being asked
      "Install Tactwell.cmd" -NoTailscale  leave out phone access with Tailscale and pairing a phone
      "Install Tactwell.cmd" -Parts voice,chat   set up only these parts without asking which (all: every part)
      "Install Tactwell.cmd" -Missing      after an update: offer only the parts still missing (run-bundled opens this)

  Safe to run again: it finds what is already done and opens Tactwell.
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$Yes,          # skips "Press Enter to go on" only; never skips a question about installing anything
    [switch]$NoLaunch,     # set up and add the shortcut, but don't start it
    [switch]$AcceptTerms,  # agrees to END-USER-TERMS.txt; -Yes does not
    [switch]$AllowAdmin,   # for a full test in Windows Sandbox, which runs everything as administrator
    [switch]$NoTailscale,  # leave out phone access with Tailscale (and pairing a phone)
    [switch]$Missing,      # after an update: only the parts still missing and never turned down; the app may be running
    [string[]]$Parts = @() # voice, mic, chat, tailscale, startup, phone or all: set these up without the question
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

$Root = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot)).TrimEnd('\')
$Dash = Join-Path $Root $LIVE_NAMES.DashboardDir
$ShortcutPath = Join-Path ([Environment]::GetFolderPath('Programs')) 'Tactwell.lnk'
$Launch = Join-Path $PSScriptRoot 'launch.ps1'
Set-Location -LiteralPath $Root   # the app's commands below read .env and voices\ from here

Say ''
if ($Missing) {
    Say "$AppName was updated. This version can set up more parts; here are the ones still missing on this PC."
} else {
    Say "Setting up $AppName for your user only. Nothing here needs an administrator, unless you choose to install Tailscale."
}
if ($DryRun) { Say 'Dry run: every step is shown and nothing is changed or installed.' }
Say ''

# ---- 1. Checks that change nothing ------------------------------------------------------------------------------

if ($PSVersionTable.PSVersion.Major -lt 5) { Fail 'This needs Windows PowerShell 5.1, which comes with Windows 10 and 11.' }

$me = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if ($me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) -and -not ($DryRun -or $AllowAdmin)) {
    # Select-Object: most PCs don't have the second value, and under StrictMode reading a missing one stops the script
    $uac = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' -ErrorAction SilentlyContinue |
        Select-Object EnableLUA, FilterAdministratorToken
    if (-not (Test-AlwaysAdmin $me.Identity.User.Value $uac.EnableLUA $uac.FilterAdministratorToken)) {
        Fail "Please double-click Install $AppName.cmd normally, not with Run as administrator. $AppName installs for your user only."
    }
}

$absent = @('start.ps1', 'pyproject.toml', '.env.example', $LIVE_NAMES.Module, $LIVE_NAMES.DashboardDir) |
    Where-Object { -not (Test-Path -LiteralPath (Join-Path $Root $_)) }
if ($absent) {
    Fail ("This folder is missing: $($absent -join ', '). Extract the whole zip first (right-click it, then Extract All), " +
          "then double-click Install $AppName.cmd in the extracted folder.")
}
if ($Root -match '[\[\]]') {
    Fail "The folder path has a [ or ] in it, which the start script can't handle. Move the folder somewhere else, for example $env:USERPROFILE\$AppName, and run this again."
}
# %TEMP% is often the short 8.3 form (C:\Users\USERNA~1\...) when the user name has a space or is long, and
# GetFullPath doesn't expand it, so the long %LOCALAPPDATA%\Temp is checked too.
$tempDirs = @($env:TEMP, $env:TMP, $(if ($env:LOCALAPPDATA) { Join-Path $env:LOCALAPPDATA 'Temp' })) | Where-Object { $_ }
$inTemp = @($tempDirs | Where-Object {
    $Root.StartsWith([IO.Path]::GetFullPath($_).TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase) })
if ($inTemp.Count -gt 0) {
    Fail "This looks like a temporary folder, which Windows can empty. Extract the zip to a folder you'll keep, for example $env:USERPROFILE\$AppName, and run it from there."
}
# OneDrive can sync a folder that has no "OneDrive" in its path (a moved Desktop or a renamed sync folder), so its
# own folders from the environment count too.
$oneDrives = @($env:OneDrive, $env:OneDriveConsumer, $env:OneDriveCommercial) | Where-Object { $_ }
$synced = ($Root -match '\\OneDrive') -or @($oneDrives | Where-Object {
    $Root.StartsWith([IO.Path]::GetFullPath($_).TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase) }).Count -gt 0
if ($synced) {
    Say ("Note: OneDrive syncs this folder, so your $AppName settings file (with any keys you add) and your data folder " +
         'would be copied to the cloud too, and OneDrive can lock or duplicate files while the app uses them. To keep them ' +
         "on this PC only, move the folder to $env:USERPROFILE\$AppName and run Install from there.")
}
# where Explorer's Extract All puts it, and the folder people empty
if ("$Root\" -match '\\Downloads\\') {
    Say ("Note: this folder is in Downloads. $AppName runs from this folder and keeps your chats, memories and settings in it, " +
         "so emptying Downloads would delete them. To keep them, close this window, move the folder to $env:USERPROFILE\$AppName " +
         'and run Install from there.')
}
if ($Root.Length -gt 150) {
    Say 'Note: this folder path is long. If building the dashboard fails, move the folder somewhere with a shorter path.'
}
Say "Folder: $Root"

if ($Missing -and (Test-TermsMissing $Root)) {
    Fail "Double-click Install $AppName.cmd first: it asks you to agree to the terms."
}
if ($Missing) {
    $already = $true   # the app is starting or running: nothing here stops it or starts a second one
} elseif (Test-AppRunning) {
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
$built = Test-Path -LiteralPath (Join-Path $Dash 'dist\index.html')
if ($BundledPy -and -not $Missing) {
    Say ''
    Say "This release carries its own Python and a built dashboard, so nothing is installed or downloaded for $AppName itself."
    $longest = Get-LongestReleasePath $Root
    $tooLong = "This folder's path is too long for this release: its deepest file needs a path of $longest characters, and " +
               "Windows stops at $MaxPath. Move the zip to a short folder, for example $env:USERPROFILE\$AppName, extract it " +
               'there, and run Install from there. Nothing was changed.'
    if ($longest -gt $MaxPath) {
        Say "Note: this folder's path is long. Its deepest file needs $longest characters, and many Windows programs stop at $MaxPath."
    }
    Say 'Checking the files in this folder against the release list...'
    $problems = Get-BundledProblems $Root
    if ($problems.Count -gt 0) {
        if ($longest -gt $MaxPath) { Fail $tooLong }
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
        $null = Open-Page $Page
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

if (-not $BundledPy -and -not $Missing) {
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

# ---- 2a. The parts: each listed with what it is, then the user keeps or leaves out each one --------------------

$PyApp = $BundledPy
if (-not $PyApp) {
    $venvApp = Join-Path $Root '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $venvApp) { $PyApp = $venvApp }
}
$env:PYTHONNOUSERSITE = '1'   # only the packages in this folder, never ones from elsewhere on the PC
# A new PC's Windows root store is filled in on demand, so Python's https (the voice and wake-word downloads) can't
# verify sites Windows hasn't met yet. The CA list that came in this folder (certifi) is used instead, unless set.
$bundledCa = Join-Path $Root 'runtime\python\Lib\site-packages\certifi\cacert.pem'
if (-not $env:SSL_CERT_FILE -and (Test-Path -LiteralPath $bundledCa)) { $env:SSL_CERT_FILE = $bundledCa }

$Skipped = @(Get-SkippedParts $Root)
$State = @{}
foreach ($p in $PartOrder) { $State[$p] = Get-PartState $Root $p $Launch }
$Offer = @($PartOrder | Where-Object { $State[$_] -eq 'missing' -and -not ($Missing -and $Skipped -contains $_) })
if ($NoTailscale) { $Offer = @($Offer | Where-Object { $_ -ne 'tailscale' -and $_ -ne 'phone' }) }

Say ''
Say "$AppName sets up these parts. Each one is optional and says what it does before it runs:"
$n = 0
$Number = @{}
foreach ($p in $PartOrder) {
    if ($Offer -contains $p) {
        $n++
        $Number[[string]$n] = $p
        Say ("  {0}  {1}: {2}" -f $n, $PartNames[$p], $(if ($UsualParts -contains $p) { 'set up with Enter' } else { 'only if you pick it' }))
    } elseif ($State[$p] -eq 'done') {
        Say ("     {0}: already set up" -f $PartNames[$p])
        continue
    } elseif ($State[$p] -eq 'missing') {
        Say ("     {0}: left out (you turned it down before; run Install $AppName.cmd to add it)" -f $PartNames[$p])
        continue
    } else {
        Say ("     {0}: not here ({1})" -f $PartNames[$p], $State[$p])
        continue
    }
    Say ('       ' + $PartWhat[$p])
}

$Asked = $false   # the parts question also covers "go on", so nobody has to come back after the downloads to press Enter
$Usual = @($Offer | Where-Object { $UsualParts -contains $_ })
$Want = @{}
foreach ($p in $PartOrder) { $Want[$p] = $false }
if ($Offer.Count -eq 0) {
    Say 'Nothing to set up here.'
} elseif ($Parts.Count -gt 0) {
    foreach ($p in $Offer) { $Want[$p] = ($Parts -contains 'all') -or ($Parts -contains $p) }
    Say ("Set up with -Parts: " + (@($Offer | Where-Object { $Want[$_] } | ForEach-Object { $PartNames[$_] }) -join ', '))
} elseif ($DryRun) {
    Say '  Dry run, would ask which parts to keep. Every step is shown below as if all were kept.'
    foreach ($p in $Offer) { $Want[$p] = $true }
} else {
    $Asked = $true
    Say ''
    if (-not $Missing) { Say "Enter also adds $AppName to the Start menu, starts it and opens it in your browser." }
    if ($Usual.Count -gt 0) { Say "Press Enter to set up: $(($Usual | ForEach-Object { $PartNames[$_] }) -join ', ')." }
    else { Say 'Press Enter for none of them.' }
    Say 'To choose yourself, type the numbers of the parts you want (for example: 1 3), all or none.'
    for ($try = 0; $try -lt 3; $try++) {
        $answer = "$(Read-Host 'Your choice')".Trim().ToLower()
        $keep = @()
        $ok = $true
        if ($answer -eq '') {
            $keep = $Usual
        } elseif ($answer -eq 'all') {
            $keep = $Offer
        } elseif ($answer -ne 'none') {
            foreach ($word in ($answer -split '[\s,]+')) {
                if ($Number.ContainsKey($word)) { $keep += $Number[$word] } else { $ok = $false }
            }
        }
        if ($ok) { break }
        Say "I didn't understand that. Press Enter, type numbers from the list, all, or none."
        $keep = @()   # three answers that weren't understood: nothing is set up
    }
    foreach ($p in $Offer) { $Want[$p] = $keep -contains $p }
    if (-not $Missing) { Say "To add a part later, double-click Install $AppName.cmd again." }
}
# a part left out now isn't offered again after an update; one set up now is off that list
if (-not $DryRun) {
    $left = @($Skipped + @($Offer | Where-Object { -not $Want[$_] }) | Where-Object { -not $Want[$_] })
    Set-SkippedParts $Root $left
}

function Show-Part([string]$Part) {
    Say ''
    Say "---- $($PartNames[$Part]) ----"
    Say $PartWhat[$Part]
}

# Waits until $Done says yes, for at most $Seconds; Enter stops waiting sooner. $true when it said yes.
function Wait-Until([scriptblock]$Done, [int]$Seconds) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if (& $Done) { return $true }
        try {
            if ([Console]::KeyAvailable -and [Console]::ReadKey($true).Key -eq 'Enter') { return (& $Done) }
        } catch { }
        Start-Sleep -Seconds 2
    }
    return (& $Done)
}

# ---- 2b. Natural voice (Supertonic) ------------------------------------------------------------------------------

$Changed = @()
if ($Want['voice']) {
    Show-Part 'voice'
    if (-not $PyApp) {
        Say "This needs $AppName's Python, which the first start sets up. Run Install $AppName.cmd again after that."
    } else {
        Say 'Its license comes next; nothing downloads unless you type yes.'
        Invoke-Change 'run python -m basil voice-download (shows the license, asks, then downloads and checks every file)' {
            & $PyApp -m $LIVE_NAMES.Module voice-download
            if ($LASTEXITCODE -eq 0) { $script:Changed += 'voice' }
            else { Say "The voice wasn't set up. Run Install $AppName.cmd again any time to try once more." }
        }
    }
}

# ---- 2c. Hands-free mic ------------------------------------------------------------------------------------------
# Silero VAD and Smart Turn come in the one-click zip (runtime\mic). The wake-word model is downloaded and checked by
# the app (python -m basil wake-download). The mic is only turned on once that model is here.

if ($Want['mic']) {
    Show-Part 'mic'
    Say 'Silero VAD (MIT) and Smart Turn (BSD) are already in this folder; they tell when you have stopped talking.'
    Invoke-Change 'run python -m basil wake-download --yes (downloads the wake-word model and checks its SHA-256)' {
        & $PyApp -m $LIVE_NAMES.Module wake-download --yes
    }
    if ($DryRun -or (Test-Path -LiteralPath (Join-Path $Root "voices\$VoskName\am"))) {
        Invoke-Change 'turn the hands-free mic on in your .env settings file' {
            Set-EnvValue $Root 'BASIL_LOCAL_MIC' 'true'
            $script:Changed += 'mic'
            Say 'The hands-free mic is on. To turn it off, set the LOCAL_MIC line in .env to false and restart.'
            Say 'If Windows asks whether apps may use the microphone, that answer is yours (Settings, Privacy, Microphone).'
        }
    } else {
        Say "The wake-word model isn't here, so the mic stays off. Run Install $AppName.cmd again to try once more."
    }
}

# ---- 2d. Free local chat with Ollama and tactwell-fast -----------------------------------------------------------

$LocalChat = 'not set up'
if ($State['chat'] -eq 'done') { $LocalChat = 'ready' }
if ($Want['chat']) {
    Show-Part 'chat'
    Say $LocalNote
    if (-not (Test-OllamaHostLocal)) {
        Say "Note: OLLAMA_HOST is set to $env:OLLAMA_HOST, so Ollama may be listening beyond this PC. $AppName's local chat only talks to this PC. I'm not changing that setting; it's yours."
    }
    $ollama = Get-OllamaExe
    if (-not $ollama) {
        $winget = Get-Command winget -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($winget) {
            Say 'Installing Ollama for your user only with winget, which downloads it from Ollama and checks it.'
            Say 'If winget asks you to agree to its terms, that answer is yours.'
            Invoke-Change 'winget install Ollama.Ollama for your user' {
                & $winget.Source install --id Ollama.Ollama --exact --source winget --scope user
                if ($LASTEXITCODE -ne 0) {
                    Say "winget couldn't install Ollama for your user only (code $LASTEXITCODE). You can get it from $OllamaPage and run this again."
                }
            }
            Update-PathFromWindows
            $ollama = Get-OllamaExe
        } else {
            Say "This PC has no winget, so I'm opening Ollama's official download page."
            $null = Open-Page $OllamaPage
            $LocalChat = 'skipped'
            Say "Local chat is skipped for now. When Ollama is installed, double-click Install $AppName.cmd again to finish it. Going on with the rest now."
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
            Say "  Dry run, would download $FastBase and make $FastModel from $FastModelfile once Ollama is open."
        } elseif (-not (Test-OllamaUp)) {
            Say 'Ollama is installed but not running. Open Ollama from the Start menu, then run this again to finish local chat.'
        } elseif (Test-FastModel) {
            Say "The $FastModel model is already on this PC."
            $LocalChat = 'ready'
        } else {
            Say "Downloading $FastBase ($FastModelSize). Ollama checks every part it downloads against its checksum."
            Invoke-Change "ollama pull $FastBase" {
                & $ollama pull $FastBase
                if ($LASTEXITCODE -ne 0) { Say "The download didn't finish (code $LASTEXITCODE). Run this again to try once more." }
            }
            Invoke-Change "ollama create $FastModel -f $FastModelfile (a 4k-context copy $AppName runs fast; nothing more downloads)" {
                & $ollama create $FastModel -f (Join-Path $Root $FastModelfile)
                if ($LASTEXITCODE -ne 0) { Say "Couldn't make $FastModel (code $LASTEXITCODE). Run this again to try once more." }
            }
            if (Test-FastModel) {
                $LocalChat = 'ready'
                Say "$FastModel is ready. $AppName uses it unless you picked another model under Systems."
            }
        }
        if ((Get-ProgramOutput $ollama @('show', $AppModel)).Code -eq 0) {
            Say "An older version's local model ($AppModel, a copy of $LocalModel) is still in Ollama. It stays; to free about 2 GB, type: ollama rm $AppModel $LocalModel"
        }
    }
}

# ---- 2e. Phone access with Tailscale -----------------------------------------------------------------------------
# Only Tailscale's own signed installer and Tailscale's own sign-in. Nothing here signs in, takes a key, or changes
# what Tailscale shares: the last step ("Pair your phone") asks the app to do that, privately, and only when kept.

$PhoneAccess = 'not set up'
if ($State['tailscale'] -eq 'done') { $PhoneAccess = 'ready' }
if ($NoTailscale) {
    Say ''
    Say 'Skipped phone access (Tailscale) with -NoTailscale.'
} elseif ($Want['tailscale']) {
    Show-Part 'tailscale'
    Say 'Nothing is opened to the internet. You need the same Tailscale account on your phone (App Store or Google Play).'
    $ts = Get-TailscaleExe
    $off = if ($ts) { @() } else { Get-DisabledServices @($TailscaleServices.Keys) }
    if ($off.Count -gt 0) {
        Say ("Tailscale's installer needs these Windows services, and they are turned off on this PC: " + ($off -join ', ') + '.')
        Say 'To turn them back on, open PowerShell as administrator and run:'
        foreach ($n in $off) { Say "    Set-Service -Name $n -StartupType $($TailscaleServices[$n])" }
        Say "Then run Install $AppName.cmd again. I'm not changing them; they're yours. Phone access is skipped; going on with the rest now."
    } elseif (-not $ts) {
        $winget = Get-Command winget -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($winget) {
            Say 'Installing Tailscale with winget, which downloads it from Tailscale and checks it.'
            Say 'Tailscale installs for the whole PC, so Windows will ask for an administrator once.'
            Say 'If winget asks you to agree to its terms, that answer is yours.'
            Invoke-Change "winget install $TailscaleWingetId" {
                & $winget.Source install --id $TailscaleWingetId --exact --source winget
                if ($LASTEXITCODE -ne 0) {
                    Say "winget couldn't install Tailscale (code $LASTEXITCODE). You can get it from $TailscalePage. Going on with the rest now."
                }
            }
            Update-PathFromWindows
            $ts = Get-TailscaleExe
        } else {
            Say "This PC has no winget, so I'm opening Tailscale's official download page."
            $null = Open-Page $TailscalePage
            Say "When Tailscale is installed and signed in, run Install $AppName.cmd again to pair your phone. Going on with the rest now."
        }
    }
    if ($ts -and -not (Test-Signed $ts $TailscalePublisher)) {
        Say "$ts doesn't carry a valid signature from Tailscale, so I won't run it. Phone access is skipped; the rest goes on."
        $ts = $null
    }
    if ($ts) {
        if ((Get-TailscaleState $ts) -eq 'Running') {
            Say 'Tailscale is installed and signed in.'
            $PhoneAccess = 'ready'
        } else {
            $ipn = Join-Path (Split-Path -Parent $ts) 'tailscale-ipn.exe'
            if (-not (Test-Path -LiteralPath $ipn) -or -not (Test-Signed $ipn $TailscalePublisher)) {
                Say 'Sign in from the Tailscale icon by the clock (or Tailscale in the Start menu) when you are ready.'
            } else {
                Invoke-Change 'open Tailscale so you can sign in there (from its icon by the clock: Log in)' { Start-Process -FilePath $ipn }
                if (-not $DryRun) {
                    Say 'In the Tailscale icon by the clock, choose Log in, and use the same account on your phone.'
                    Say 'Waiting up to 5 minutes for the sign-in. Press Enter to stop waiting and go on.'
                    if (Wait-Until { (Get-TailscaleState $ts) -eq 'Running' } 300) {
                        Say 'Tailscale is signed in.'
                        $PhoneAccess = 'ready'
                    } else {
                        Say 'Not signed in yet. Sign in from the Tailscale icon by the clock any time, then run this again to pair your phone.'
                    }
                }
            }
        }
    }
}

# ---- 3. One question, then start.ps1 does the setup -------------------------------------------------------------

if (-not $Missing) {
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
if ($Want['startup']) { Say "  - add a shortcut in your Startup folder, so $AppName starts when you sign in" }
if (-not $NoLaunch) { Say "  - start $AppName and open $AppUrl in your browser" }
Say 'Nothing outside this folder changes apart from those shortcuts and anything you chose to install above.'
if (-not ($DryRun -or $Yes -or $already -or $Asked)) {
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
}   # end: not -Missing

# ---- 4a. Start at sign-in: a shortcut in the user's own Startup folder (no admin, no scheduled task) -------------

if ($Want['startup']) {
    Show-Part 'startup'
    $startArgs = Get-StartupArgs $Launch
    $makeStartup = $true
    if (Test-Path -LiteralPath $StartupPath) {
        $old = (New-Object -ComObject WScript.Shell).CreateShortcut($StartupPath)
        if ($DryRun) {
            Say "  Dry run, would ask: a $AppName shortcut in the Startup folder already opens something else; replace it?"
            $makeStartup = $false
        } elseif ((Read-Host "A Startup shortcut called $AppName already opens: $($old.Arguments). Type yes to replace it").Trim() -ne 'yes') {
            $makeStartup = $false
            Say 'Kept the old Startup shortcut.'
        }
    }
    if ($makeStartup) {
        Invoke-Change "add the Startup shortcut $StartupPath ($AppName starts at sign-in, no browser window)" {
            $lnk = (New-Object -ComObject WScript.Shell).CreateShortcut($StartupPath)
            $lnk.TargetPath = $PsExe
            $lnk.Arguments = $startArgs
            $lnk.WorkingDirectory = $Root
            $lnk.Description = "Start $AppName when you sign in to Windows"
            $lnk.WindowStyle = 7
            $lnk.Save()
            Say "Added. To stop it, delete $AppName from the Startup folder (Win+R, shell:startup) or run Uninstall $AppName.cmd."
        }
    }
}

# ---- 4b. Which chat they'll get, and what a Claude key is ------------------------------------------------------

Say ''
if ($LocalChat -eq 'ready') {
    Say "Chat: free local chat is ready ($FastModel on this PC)."
} else {
    Say "Chat: local chat isn't set up yet. Run Install $AppName.cmd again any time to set it up."
}
foreach ($line in $ClaudeNote) { Say $line }

if (-not $DryRun) {   # the update after this one offers only parts still missing then, once
    try {
        $offered = Get-SkippedPartsFile $Root
        [IO.File]::WriteAllText((Join-Path (Split-Path -Parent $offered) 'setup-offered.txt'), (Get-AppVersion $Root))
    } catch { }
}

# ---- 5. Start it ------------------------------------------------------------------------------------------------

$code = 0
if ($Missing) {
    if ($Want['phone'] -and -not (Test-AppRunning)) {
        Say "Waiting for $AppName to finish starting, for the phone step..."
        [void](Wait-Until { Test-AppRunning } 300)
    }
    if (($Changed.Count -gt 0) -and (Test-AppRunning) -and -not $DryRun) {
        Say ''
        if ((Read-Host "$AppName uses the new voice or mic after a restart. Type restart to restart it now, Enter leaves it").Trim() -eq 'restart') {
            Stop-AppProcesses $Root
            Start-Process -FilePath $PsExe -ArgumentList ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Minimized -File "' + $Launch + '" -AtSignIn') -WorkingDirectory $Root
            [void](Wait-Until { Test-AppRunning } 300)
        }
    }
} elseif ($NoLaunch) {
    Say "Done. To start: open the Start menu and click $AppName."
    exit 0
} else {
    & $Launch -DryRun:$DryRun -FromInstaller
    $code = $LASTEXITCODE
}
if ($code -ne 0) { exit $code }

# ---- 6. Pair your phone: a QR code here, made by the running app -------------------------------------------------
# The app's own "Connect a phone" (python -m basil phone-pair): Tailscale serve, private to the user's own devices and
# never funnel, and a new key for this one phone. The QR code carries that key, so it is cleared once scanned.

if ($Want['phone']) {
    Show-Part 'phone'
    if ($PhoneAccess -ne 'ready' -and -not $DryRun) {
        Say "Tailscale isn't signed in on this PC, so there's nothing to pair yet. Later: Connections, This phone, Connect a phone."
    } else {
        Say "This gives $AppName a private https address that only your own Tailscale devices can open (tailscale serve,"
        Say 'never funnel), and makes a key for this one phone. On the phone first: install Tailscale from the App Store'
        Say 'or Google Play, sign in with the same account and turn it on.'
        if (-not $PyApp) { $PyApp = Join-Path $Root '.venv\Scripts\python.exe' }
        Invoke-Change 'run python -m basil phone-pair (Connect a phone, then the QR code here)' {
            for ($try = 0; $try -lt 5; $try++) {
                & $PyApp -m $LIVE_NAMES.Module phone-pair
                $pc = $LASTEXITCODE
                if ($pc -eq 0) {
                    [void](Read-Host 'Press Enter once the phone has opened it (the code is then cleared from this window)')
                    Clear-Host
                    Say "Phone paired. A lost phone: revoke its key in $AppName under Systems, Device keys."
                    break
                }
                if ($pc -ne 2) {
                    Say "Pair later from ${AppName}: Connections, This phone, Connect a phone."
                    break
                }
                $answer = (Read-Host 'Do that, then press Enter to try again. Type open for that Tailscale page, or skip').Trim().ToLower()
                if ($answer -eq 'skip') { Say "Skipped. Pair later from ${AppName}: Connections, This phone, Connect a phone."; break }
                if ($answer -eq 'open') { $null = Open-Page $TailscaleAdminDns 'Tailscale page'; [void](Read-Host 'Press Enter when that is done') }
            }
        }
    }
}

if ($DryRun) {
    Say ''
    Say 'Dry run finished. Nothing was changed or installed.'
}
if ($Missing -and -not $DryRun) {   # its own window, opened after an update: keep it until it has been read
    Say ''
    Say "Done. To add a part later, double-click Install $AppName.cmd in $Root."
    [void](Read-Host 'Press Enter to close this window')
}
if ($Asked -and -not $Missing) {   # the window closes by itself now, unless something in it still has to be read
    $lost = @($PartOrder | Where-Object { $Want[$_] -and $_ -ne 'phone' -and (Get-PartState $Root $_ $Launch) -eq 'missing' })
    if ($lost.Count -gt 0) {
        Say ''
        Say "Not set up yet: $(($lost | ForEach-Object { $PartNames[$_] }) -join ', '). The reason is above. Double-click Install $AppName.cmd to try again."
        [void](Read-Host 'Press Enter to close this window')
    }
}
exit 0
