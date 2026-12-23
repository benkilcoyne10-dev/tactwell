# Shared by install.ps1 and launch.ps1. Windows PowerShell 5.1. Dot-sourced; changes nothing by itself.
# Every change on disk or to the PC goes through Invoke-Change, so -DryRun shows it and does nothing.

Set-StrictMode -Version 2.0

# BEGIN LIVE_NAMES: internal names the live app still uses. Change them only here.
$LIVE_NAMES = @{
    Module       = 'basil'       # python -m <Module> doctor / serve
    DashboardDir = 'hud'         # dashboard source; <DashboardDir>\dist\index.html once built
    AppHost      = '127.0.0.1'   # the app only listens on this computer
    AppPort      = 8765
}
# END LIVE_NAMES

$AppName = 'Tactwell'
$AppUrl = 'http://' + $LIVE_NAMES.AppHost + ':' + $LIVE_NAMES.AppPort
$MinPython = [version]'3.11'
$PsExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$PythonPage = 'https://www.python.org/downloads/windows/'
$NodePage = 'https://nodejs.org/en/download'

# ---- One-zip release: a private Python inside this folder -----------------------------------------------------
# The release build (build_release.py) puts Python and the app's packages in runtime\python and lists every shipped
# file with its SHA-256 in MANIFEST.sha256. Then nothing needs to be installed or downloaded for the app itself.
$RuntimePython = 'runtime\python\python.exe'
$ManifestName = 'MANIFEST.sha256'
$TermsAccepted = 'installer\terms-accepted.txt'   # written by install.ps1 when the terms are agreed to

# A one-zip release (it has runtime\python) starts only after that. start.ps1 repeats this check on its own.
function Test-TermsMissing([string]$Root) {
    return (Test-Path -LiteralPath (Join-Path $Root $RuntimePython)) -and
        -not (Test-Path -LiteralPath (Join-Path $Root $TermsAccepted))
}

function Get-BundledPython([string]$Root) {
    $exe = Join-Path $Root $RuntimePython
    $man = Join-Path $Root $ManifestName
    if ((Test-Path -LiteralPath $exe -PathType Leaf) -and (Test-Path -LiteralPath $man -PathType Leaf)) { return $exe }
    return $null
}

# Files from the manifest that are missing or changed since the release was built. Only the private Python and the
# app's code are checked; your .env and data are never in the manifest.
function Get-BundledProblems([string]$Root) {
    $bad = New-Object System.Collections.Generic.List[string]
    $lines = [IO.File]::ReadAllLines((Join-Path $Root $ManifestName))
    $count = 0
    foreach ($line in $lines) {
        $m = [regex]::Match($line, '^([0-9a-f]{64})  ([^\x00-\x1f]+)$')
        if (-not $m.Success) { continue }
        $want = $m.Groups[1].Value
        $rel = $m.Groups[2].Value
        $count++
        if ($rel -match '(^|[\\/])\.\.([\\/]|$)' -or $rel -match '^[\\/]' -or $rel -match ':') { $bad.Add($rel); continue }
        $p = Join-Path $Root ($rel -replace '/', '\')
        if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { $bad.Add($rel); continue }
        $got = (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($got -ne $want) { $bad.Add($rel) }
    }
    if ($count -eq 0) { $bad.Add($ManifestName) }
    return ,$bad
}

# Windows stops most programs, and Explorer's Extract All, at 259 characters for a full file path unless long
# paths are turned on. A deep folder such as OneDrive - Company\Desktop\<zip name>\release can pass that for the
# deepest files in runtime\python\Lib\site-packages. Returns how long the longest release file's path is here.
$MaxPath = 259
function Get-LongestReleasePath([string]$Root) {
    $list = Join-Path $Root $ManifestName
    if (-not (Test-Path -LiteralPath $list -PathType Leaf)) { return 0 }
    $longest = 0
    foreach ($line in [IO.File]::ReadAllLines($list)) {
        $m = [regex]::Match($line, '^[0-9a-f]{64}  ([^\x00-\x1f]+)$')
        if ($m.Success -and $m.Groups[1].Value.Length -gt $longest) { $longest = $m.Groups[1].Value.Length }
    }
    if ($longest -eq 0) { return 0 }
    return $Root.Length + 1 + $longest
}

# ---- Free local chat with Ollama --------------------------------------------------------------------------------
$OllamaPage = 'https://ollama.com/download'
$OllamaUrl = 'http://127.0.0.1:11434'
# Up to 0.1.4 the installer downloaded $LocalModel and named a copy $AppModel. From 0.1.5 it makes $FastModel (below),
# which the app uses whenever Ollama has it; the old copy is left alone (the installer only says how to remove it).
$LocalModel = 'llama3.2'
$AppModel = 'tactwell'       # the name the app asks Ollama for (0.1.3 and earlier: 'basil')
$FastModelSize = 'about 2.5 GB'
$ConsoleUrl = 'https://platform.claude.com/'
$LocalNote = ('Local chat runs on this PC: it is free and private, but on a typical PC it is slower and less ' +
              'capable than Claude, and it cannot search the web or look at pictures.')
$ClaudeNote = @(
    "About Claude: your Claude app account (Free or Pro) won't work here. Claude in $AppName needs a separate",
    "API key, which you pay for as you use it. You make one in Anthropic's Console ($ConsoleUrl), a separate",
    'account and bill from the Claude app. If you do, set a monthly spend limit there first.',
    "No key? Local chat is free and works on your PC. You don't need a key to use $AppName."
)

# Where Ollama's own installer puts it for one user, or wherever PATH finds it.
function Get-OllamaExe {
    $c = Get-Command ollama -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($c) { return $c.Source }
    if ($env:LOCALAPPDATA) {
        $p = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
        if (Test-Path -LiteralPath $p) { return $p }
    }
    return $null
}

function Test-OllamaUp {
    try {
        $r = Invoke-RestMethod -Uri ($OllamaUrl + '/api/version') -TimeoutSec 2 -UseBasicParsing
        return [bool]$r.version
    } catch {
        return $false
    }
}

# ---- Phone access with Tailscale (optional) ---------------------------------------------------------------------
# "Connect a phone" in the app uses Tailscale for a private https address. The installer can offer to install it
# from Tailscale's own signed package and open Tailscale's own app to sign in. It never signs in for the user, never
# takes a Tailscale key, and only ever asks tailscale.exe for its status.
$TailscaleWingetId = 'Tailscale.Tailscale'
$TailscalePage = 'https://tailscale.com/download/windows'
$TailscalePublisher = 'Tailscale Inc'
$TailscaleAdminDns = 'https://login.tailscale.com/admin/dns'   # where MagicDNS and HTTPS certificates are turned on

# Where Tailscale's installer puts it (it installs for the whole PC), or wherever PATH finds it.
function Get-TailscaleExe {
    $c = Get-Command tailscale -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($c) { return $c.Source }
    foreach ($dir in @($env:ProgramFiles, ${env:ProgramFiles(x86)})) {
        if (-not $dir) { continue }
        $p = Join-Path $dir 'Tailscale\tailscale.exe'
        if (Test-Path -LiteralPath $p) { return $p }
    }
    return $null
}

# Windows services Tailscale's own installer needs. When one is turned off (Disabled), its installer fails with a
# vague error, so the step checks first, says which and how to turn it back on, and changes nothing. Read-only.
$TailscaleServices = [ordered]@{ Dnscache = 'Automatic'; iphlpsvc = 'Automatic'; netprofm = 'Manual'; WinHttpAutoProxySvc = 'Manual' }  # Windows' defaults
function Get-DisabledServices([string[]]$Names) {
    $off = @()
    foreach ($n in $Names) {
        $svc = Get-Service -Name $n -ErrorAction SilentlyContinue
        if ($svc -and "$($svc.StartType)" -eq 'Disabled') { $off += $n }
    }
    return ,$off
}

# Running (signed in and on), NeedsLogin, Stopped, ... or '' when Tailscale's service didn't answer. Read-only.
function Get-TailscaleState([string]$Exe) {
    $r = Get-ProgramOutput $Exe @('status', '--json')
    try {
        $data = $r.Text | ConvertFrom-Json -ErrorAction Stop
        return [string]$data.BackendState
    } catch {
        return ''
    }
}
# ---- end Tailscale ----------------------------------------------------------------------------------------------

# ---- One-step setup: the parts Install offers, each shown and skippable -----------------------------------------
# Install lists every part with what it is, its size and whether it is already done, then sets up the ones the user
# keeps. After an update, run-bundled.ps1 opens Install -Missing once, which offers only what is still missing and
# was never turned down. Nothing here runs without being listed first.
# The fast local model the installer makes (config\ollama\tactwell-fast.Modelfile) and what it is made from.
$FastModel = 'tactwell-fast'
$FastBase = 'qwen3:4b-instruct-2507-q4_K_M'
$FastModelfile = 'config\ollama\tactwell-fast.Modelfile'

$PartOrder = @('voice', 'mic', 'chat', 'tailscale', 'startup', 'phone')
$PartNames = @{
    voice     = 'Natural voice'
    mic       = 'Hands-free mic'
    chat      = 'Free local chat'
    tailscale = 'Phone access (Tailscale)'
    startup   = 'Start at sign-in'
    phone     = 'Pair your phone'
}
$UsualParts = @('chat', 'startup')   # what Enter sets up: no license to read, no account, no administrator, no open mic
$PartWhat = @{
    voice     = 'Supertonic, a natural voice that runs on this PC. A 267 MB download from Supertone; you see its license and say yes first.'
    mic       = "Listens on this PC's microphone for ""hey $AppName"" and answers out loud. The wake word is heard by a small model on this PC (Vosk, about 40 MB from alphacephei.com); nothing is sent anywhere to listen."
    chat      = "Ollama and the $FastModel model (Qwen3 4B, about 2.5 GB from Ollama), so $AppName chats for free on this PC with no account."
    tailscale = 'A free private network between your own devices, so your phone reaches this PC away from home. Windows asks for an administrator once.'
    startup   = "$AppName starts by itself when you sign in to Windows, without opening a browser window."
    phone     = 'At the end, a QR code your phone scans to open the app, already signed in with its own key. Needs Tailscale on the phone too.'
}

# The wake-word model for the hands-free mic: Vosk's small English model (Apache 2.0). The app downloads and checks it
# (python -m basil wake-download, basil\voice\wakemodel.py) into voices\, which updates never touch.
$VoskName = 'vosk-model-small-en-us-0.15'
$MicModels = @('runtime\mic\silero_vad.onnx', 'runtime\mic\smart-turn-v3.2-cpu.onnx')   # in the one-click zip

$StartupPath = Join-Path ([Environment]::GetFolderPath('Startup')) "$AppName.lnk"
function Get-StartupArgs([string]$Launch) {
    return '-NoProfile -ExecutionPolicy Bypass -WindowStyle Minimized -File "' + $Launch + '" -AtSignIn'
}

function Test-FastModel {
    try {
        $r = Invoke-RestMethod -Uri ($OllamaUrl + '/api/tags') -TimeoutSec 3 -UseBasicParsing
    } catch {
        return $false
    }
    foreach ($m in @($r.models)) {
        if ($m.name -eq $FastModel -or $m.name -eq ($FastModel + ':latest')) { return $true }
    }
    return $false
}

# KEY=value in .env, read the way the app reads it (first line wins, quotes dropped); '' when it isn't there.
function Get-EnvValue([string]$Root, [string]$Key) {
    $envFile = Join-Path $Root '.env'
    if (-not (Test-Path -LiteralPath $envFile)) { return '' }
    foreach ($line in [IO.File]::ReadAllLines($envFile)) {
        $m = [regex]::Match($line, '^\s*(?:export\s+)?' + [regex]::Escape($Key) + '\s*=(.*)$')
        if (-not $m.Success) { continue }
        $v = $m.Groups[1].Value.Trim()
        if ($v -match '^(["''])(.*)\1$') { $v = $Matches[2] }
        return $v
    }
    return ''
}

# Sets KEY=value in .env: the first KEY= line is replaced, or the line is added at the end. .env is made from
# .env.example first when it isn't there yet. Every other line stays exactly as it was.
function Set-EnvValue([string]$Root, [string]$Key, [string]$Value) {
    $envFile = Join-Path $Root '.env'
    if (-not (Test-Path -LiteralPath $envFile)) {
        Copy-Item -LiteralPath (Join-Path $Root '.env.example') -Destination $envFile
    }
    $lines = New-Object Collections.Generic.List[string]
    $lines.AddRange([string[]][IO.File]::ReadAllLines($envFile))
    $done = $false
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match ('^\s*(?:export\s+)?' + [regex]::Escape($Key) + '\s*=')) {
            $lines[$i] = "$Key=$Value"
            $done = $true
            break
        }
    }
    if (-not $done) { $lines.Add("$Key=$Value") }
    [IO.File]::WriteAllLines($envFile, $lines.ToArray(), (New-Object Text.UTF8Encoding($false)))
}

function Test-StartupShortcut([string]$Launch) {
    if (-not (Test-Path -LiteralPath $StartupPath)) { return $false }
    return ((New-Object -ComObject WScript.Shell).CreateShortcut($StartupPath).Arguments -eq (Get-StartupArgs $Launch))
}

# done, missing, or why it can't be set up here. Read-only, and quick: no download, nothing started.
function Get-PartState([string]$Root, [string]$Part, [string]$Launch) {
    $bundled = Get-BundledPython $Root
    switch ($Part) {
        'voice' {
            if (Test-Path -LiteralPath (Join-Path $Root 'voices\supertonic\onnx\vocoder.onnx')) { return 'done' }
            if (-not $bundled -and -not (Test-Path -LiteralPath (Join-Path $Root '.venv\Scripts\python.exe'))) {
                return 'after the first start'
            }
            return 'missing'
        }
        'mic' {
            if (-not $bundled) { return 'one-click zip only' }
            foreach ($m in $MicModels) {
                if (-not (Test-Path -LiteralPath (Join-Path $Root $m))) { return 'not in this release' }
            }
            if ((Get-EnvValue $Root 'BASIL_LOCAL_MIC') -match '^(1|true|yes|on)$' -and
                    (Test-Path -LiteralPath (Join-Path $Root "voices\$VoskName\am"))) { return 'done' }
            return 'missing'
        }
        'chat' {
            if ((Get-OllamaExe) -and (Test-OllamaUp) -and (Test-FastModel)) { return 'done' }
            return 'missing'
        }
        'tailscale' {
            $ts = Get-TailscaleExe
            if ($ts -and (Test-Signed $ts $TailscalePublisher) -and (Get-TailscaleState $ts) -eq 'Running') { return 'done' }
            return 'missing'
        }
        'startup' {
            if (Test-StartupShortcut $Launch) { return 'done' }
            return 'missing'
        }
        'phone' {
            try {
                $d = Invoke-RestMethod -Uri ($AppUrl + '/api/devices') -TimeoutSec 3 -UseBasicParsing
                if (@($d.devices | Where-Object { -not $_.revoked }).Count -gt 0) { return 'done' }
            } catch { }
            return 'missing'
        }
    }
    return 'missing'
}

# Parts turned down in an earlier run: an update doesn't offer them again (a plain run of Install still lists them).
function Get-SkippedPartsFile([string]$Root) {
    $data = Get-CustomDataDir $Root
    if (-not $data) { $data = Join-Path $Root 'data' }
    return (Join-Path $data 'setup-skipped.txt')
}

function Get-SkippedParts([string]$Root) {
    $f = Get-SkippedPartsFile $Root
    if (-not (Test-Path -LiteralPath $f)) { return @() }
    return @([IO.File]::ReadAllLines($f) | ForEach-Object { $_.Trim() } | Where-Object { $PartOrder -contains $_ })
}

function Set-SkippedParts([string]$Root, [string[]]$Parts) {
    $f = Get-SkippedPartsFile $Root
    [void](New-Item -ItemType Directory -Force -Path (Split-Path -Parent $f))
    [IO.File]::WriteAllLines($f, [string[]]@($Parts | Sort-Object -Unique), (New-Object Text.UTF8Encoding($false)))
}

# The version in this folder (basil\release.py), for the one offer per update.
function Get-AppVersion([string]$Root) {
    $f = Join-Path $Root ($LIVE_NAMES.Module + '\release.py')
    if (-not (Test-Path -LiteralPath $f)) { return '' }
    $m = [regex]::Match([IO.File]::ReadAllText($f), '(?m)^VERSION\s*=\s*"([0-9.]+)"')
    if ($m.Success) { return $m.Groups[1].Value }
    return ''
}
# ---- end one-step setup -----------------------------------------------------------------------------------------

# OLLAMA_HOST is Ollama's own setting. Unset, or this PC only, is what local chat expects.
function Test-OllamaHostLocal {
    $h = $env:OLLAMA_HOST
    if (-not $h) { return $true }
    return ($h -match '^(https?://)?(127\.0\.0\.1|localhost|\[::1\])(:\d+)?/?$')
}

# True when this account runs every program as administrator (UAC is off, or it is the built-in Administrator):
# double-clicking "normally" is then elevated too, so the installer can't ask for that. $Lua and $Filter are the
# EnableLUA and FilterAdministratorToken values under Policies\System; empty means Windows' default.
function Test-AlwaysAdmin([string]$Sid, $Lua, $Filter) {
    return ("$Lua" -eq '0') -or ($Sid -like 'S-1-5-21-*-500' -and "$Filter" -ne '1')
}

function Say([string]$Text) { Write-Host $Text }
function Fail([string]$Text) {
    Write-Host ''
    Write-Host $Text -ForegroundColor Red
    exit 2
}

function Invoke-Change([string]$What, [scriptblock]$Do) {
    if ($DryRun) {
        Say "  Dry run, would: $What"
        return
    }
    & $Do
}

# Opens a page, and always says its address. A PC with no default browser (a fresh Windows Server, say) can't open
# one, and Start-Process then throws ("The operation attempted is not supported"): that is said and the caller goes
# on. Every page the installer or the launcher opens goes through here. Returns whether it opened.
function Open-Page([string]$Page, [string]$Label = 'Download link') {
    Say "  ${Label}: $Page"
    try {
        Invoke-Change "open $Page" { Start-Process $Page -ErrorAction Stop }
        return $true
    } catch {
        Say "  This PC couldn't open it ($($_.Exception.Message)). Copy the address into a browser."
        return $false
    }
}

# Runs a program and returns its output and exit code without stopping on text it writes to stderr
# (Windows PowerShell 5.1 turns that text into a stopping error when $ErrorActionPreference is Stop).
function Get-ProgramOutput([string]$Exe, [string[]]$Arguments) {
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = "$(& $Exe @Arguments 2>&1)"
        return @{ Text = $out; Code = $LASTEXITCODE }
    } catch {
        return @{ Text = "$_"; Code = 1 }
    } finally {
        $ErrorActionPreference = $old
    }
}

# The Microsoft Store placeholder python.exe is a zero-byte file under WindowsApps. It prints a line about the
# Store, or nothing, and exits 9009 instead of printing a version. A real Python from the Store prints a version.
function Test-StoreStub([string]$Exe, [string]$Text, $Code) {
    if ($Text -match 'Python \d+\.\d+') { return $false }
    if ($Text -match 'Microsoft Store|App execution aliases') { return $true }
    if ($Code -eq 9009) { return $true }
    $item = Get-Item -LiteralPath $Exe -Force -ErrorAction SilentlyContinue
    if ($item -and ($item.Length -eq 0)) { return $true }
    return $false
}

function Get-VersionOf([string]$Exe, [string[]]$Pre) {
    $r = Get-ProgramOutput $Exe ($Pre + @('--version'))
    $m = [regex]::Match($r.Text, 'Python (\d+)\.(\d+)\.(\d+)')
    if (-not $m.Success) { return @{ Ok = $false; Text = $r.Text; Code = $r.Code } }
    return @{ Ok = $true; Version = [version]"$($m.Groups[1].Value).$($m.Groups[2].Value).$($m.Groups[3].Value)" }
}

# start.ps1 uses "py -3" when the py launcher exists, otherwise "python". This finds what it will get.
# Tag is set when py's default 3.x is too old but py knows a newer one; Use-PythonTag passes it to start.ps1.
function Get-PythonPlan {
    $py = Get-Command py -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($py) {
        $v = Get-VersionOf $py.Source @('-3')
        if ($v.Ok -and $v.Version -ge $MinPython) { return @{ Ready = $true; Version = $v.Version; Tag = ''; Exe = $py.Source } }
        foreach ($tag in @('3.14', '3.13', '3.12', '3.11')) {
            $v2 = Get-VersionOf $py.Source @("-$tag")
            if ($v2.Ok -and $v2.Version -ge $MinPython) { return @{ Ready = $true; Version = $v2.Version; Tag = $tag; Exe = $py.Source } }
        }
        if ($v.Ok) { return @{ Ready = $false; Why = "Python $($v.Version) is installed, but $AppName needs Python 3.11 or newer." } }
        return @{ Ready = $false; Why = "The py launcher is installed, but it found no Python 3.11 or newer." }
    }
    $p = Get-Command python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $p) { return @{ Ready = $false; Why = "Python isn't installed. $AppName needs Python 3.11 or newer." } }
    $r = Get-ProgramOutput $p.Source @('--version')
    if (Test-StoreStub $p.Source $r.Text $r.Code) {
        return @{ Ready = $false; Why = "The python command on this PC only points to the Microsoft Store; Python itself isn't installed yet." }
    }
    $v = Get-VersionOf $p.Source @()
    if (-not $v.Ok) { return @{ Ready = $false; Why = "python is on this PC but didn't say its version, so I can't use it." } }
    if ($v.Version -lt $MinPython) { return @{ Ready = $false; Why = "Python $($v.Version) is installed, but $AppName needs Python 3.11 or newer." } }
    return @{ Ready = $true; Version = $v.Version; Tag = ''; Exe = $p.Source }
}

# For this window and the programs it starts only: py -3 then picks the newer Python. Nothing is saved.
function Use-PythonTag($Plan) {
    if ($Plan.Tag) {
        $env:PY_PYTHON = $Plan.Tag
        $env:PY_PYTHON3 = $Plan.Tag
    }
}

# The dashboard's build tool asks for Node 20.19 or newer in 20.x, or 22.12 or newer (Node 21 is refused).
function Test-NodeVersion([string]$Text) {
    $m = [regex]::Match($Text, '^v?(\d+)\.(\d+)')
    if (-not $m.Success) { return $false }
    $major = [int]$m.Groups[1].Value
    $minor = [int]$m.Groups[2].Value
    if ($major -ge 23) { return $true }
    if ($major -eq 22) { return ($minor -ge 12) }
    if ($major -eq 20) { return ($minor -ge 19) }
    return $false
}

function Get-NodePlan {
    $node = Get-Command node -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $node) { return @{ Ready = $false; Why = "Node.js isn't installed. It's needed once, to build the $AppName dashboard." } }
    $r = Get-ProgramOutput $node.Source @('--version')
    $ver = ($r.Text -split '\s')[0]
    if (-not (Test-NodeVersion $ver)) {
        return @{ Ready = $false; Why = "Node.js $ver is installed, but building the dashboard needs Node.js 22 LTS (22.12 or newer)." }
    }
    $npm = Get-Command npm -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $npm) { return @{ Ready = $false; Why = "Node.js is installed but npm, which comes with it, wasn't found." } }
    return @{ Ready = $true; Version = $ver }
}

# Asks the app itself. /api/ping answers without a token.
function Test-AppRunning {
    try {
        $r = Invoke-RestMethod -Uri ($AppUrl + '/api/ping') -TimeoutSec 3 -UseBasicParsing
        return [bool]($r.ok -eq $true -and $null -ne $r.hardware -and $null -ne $r.brain)  # Tactwell's own ping, 0.1.6 on
    } catch {
        return $false
    }
}

function Test-PortBusy {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $task = $client.ConnectAsync($LIVE_NAMES.AppHost, [int]$LIVE_NAMES.AppPort)
        return ($task.Wait(800) -and $client.Connected)
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

# PATH as Windows has it now, so a program winget just installed is found in this window.
function Update-PathFromWindows {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = (@($machine, $user) | Where-Object { $_ }) -join ';'
}

# A program installed for you is used only if Windows says its signature is valid and from this publisher.
function Test-Signed([string]$Exe, [string]$Publisher) {
    $sig = Get-AuthenticodeSignature -LiteralPath $Exe
    if ($sig.Status -ne 'Valid') { return $false }
    if ($null -eq $sig.SignerCertificate) { return $false }
    return ($sig.SignerCertificate.Subject -match [regex]::Escape($Publisher))
}

# ---- Updates: the app downloads and checks them (python -m basil updates); launch.ps1 installs them --------------
# What an update replaces: all the zip ships that the app runs or reads. Your data\, .env, voices\ and your own files
# in config\ are never part of it. The installer already on the PC installs the next version, so what this list
# leaves out stays old one release longer.
# installer\ comes last: an install moves the items out in this order and the new ones in the other way round, so
# installer\launch.ps1 (what the Start menu runs, and what puts a cut-short install right) is gone for one move only
function Get-UpdateItems {
    return @('runtime', $LIVE_NAMES.Module, ($LIVE_NAMES.DashboardDir + '\dist'), 'licenses', 'scripts',
             'config\ollama', '.env.example', 'SECURITY.md',
             $ManifestName, 'BUILD-INFO.json', "Start $AppName.cmd", "Install $AppName.cmd", 'installer')
}

# The data folder .env or the environment names, when it is not <app>\data; otherwise ''. Read as the app reads it:
# the environment first, then the first BASIL_DATA_DIR line in .env, quotes and a trailing " # note" dropped.
function Get-CustomDataDir([string]$Root) {
    $value = [string]$env:BASIL_DATA_DIR
    $envFile = Join-Path $Root '.env'
    if (-not $value -and (Test-Path -LiteralPath $envFile)) {
        foreach ($line in [IO.File]::ReadAllLines($envFile)) {
            $m = [regex]::Match($line, '^\s*(?:export\s+)?BASIL_DATA_DIR\s*=(.*)$')
            if (-not $m.Success) { continue }
            $value = $m.Groups[1].Value.Trim()
            if ($value -match '^(["''])(.*)\1$') { $value = $Matches[2] }
            elseif ($value.Contains(' #')) { $value = $value.Substring(0, $value.IndexOf(' #')).TrimEnd() }
            if (-not $value) { $value = '.' }   # the app reads an empty value as the app folder itself
            break
        }
    }
    if (-not $value) { return '' }
    try {
        $full = [IO.Path]::GetFullPath([IO.Path]::Combine($Root, $value)).TrimEnd('\')
    } catch {
        return $value
    }
    if ($full -eq [IO.Path]::GetFullPath((Join-Path $Root 'data')).TrimEnd('\')) { return '' }
    return $full
}

function Test-UpdateWanted([string]$Root) {
    $u = Join-Path $Root 'data\updates'
    if (-not (Test-Path -LiteralPath (Join-Path $u 'ready.json'))) { return $false }
    if (Test-Path -LiteralPath (Join-Path $u 'auto-off')) { return (Test-Path -LiteralPath (Join-Path $u 'approved')) }
    return $true
}

# Ends every program running from the app folder (a Python left behind, the app's own window), never this one.
function Stop-AppProcesses([string]$Root) {
    $prefix = $Root.TrimEnd('\') + '\'
    $window = $prefix + 'installer\run-bundled.ps1'
    $procs = @(Get-CimInstance Win32_Process | Where-Object {
        $_.ProcessId -ne $PID -and (
            ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) -or
            ($_.CommandLine -and $_.CommandLine.IndexOf($window, [StringComparison]::OrdinalIgnoreCase) -ge 0)) })
    foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
    foreach ($p in $procs) { Wait-Process -Id $p.ProcessId -Timeout 15 -ErrorAction SilentlyContinue }
}

# Under data\updates\ an app file's path is up to 22 characters longer than where it runs, and a version that ran also
# holds the .pyc files Python wrote. Past 259 characters Windows PowerShell 5.1 can only create, see or delete a file
# through a \\?\ path; without one a delete leaves such files behind and reports nothing.
function Get-LongPath([string]$Path) {
    $full = [IO.Path]::GetFullPath($Path)
    if ($full -match '^[A-Za-z]:\\') { return '\\?\' + $full }
    return $full
}

# Deletes a folder or file whatever the length of the paths in it. Never throws; $true once it is gone.
function Remove-Tree([string]$Path) {
    try {
        $long = Get-LongPath $Path
        if (Test-Path -LiteralPath $long) { Remove-Item -LiteralPath $long -Recurse -Force -ErrorAction SilentlyContinue }
        if (Test-Path -LiteralPath $long -PathType Container) { [IO.Directory]::Delete($long, $true) }   # a second way
        return -not (Test-Path -LiteralPath $long)
    } catch {
        return $false
    }
}

# Takes folders under data\updates out of use: each is renamed to trash-* in one move, so nothing can take it for
# what it was, then all trash is deleted. What can't be deleted now (a file held open) stays as trash, which nothing
# reads, and is tried again at the next start.
function Remove-UpdateFolders([string]$Root, [string[]]$Names = @()) {
    $u = Join-Path $Root 'data\updates'
    if (-not (Test-Path -LiteralPath $u)) { return }
    foreach ($name in $Names) {
        $p = Join-Path $u $name
        if (Test-Path -LiteralPath $p) {
            try { [IO.Directory]::Move($p, (Join-Path $u ('trash-' + [guid]::NewGuid().ToString('N').Substring(0, 8)))) } catch { }
        }
    }
    Get-ChildItem -LiteralPath $u -Directory -Filter 'trash-*' | ForEach-Object { [void](Remove-Tree $_.FullName) }
}

# data\updates\can-undo is written before the first file moves into previous\, and deleted first when that version is
# done with: the new one said it started, or everything was put back. previous\ is only ever put back while that
# file is there, so a previous\ that was partly deleted, or left by a delete that failed, is never taken for a version.
$UndoMarker = 'can-undo'
$UpdateWaits = $false   # set by Install-StagedUpdate when the update only has to wait (not enough disk space)

function Remove-PreviousVersion([string]$Root) {
    Remove-Item -LiteralPath (Join-Path $Root "data\updates\$UndoMarker") -Force -ErrorAction SilentlyContinue
    Remove-UpdateFolders $Root @('previous', 'failed', 'db-backup')
}

# Run at every start: trash an earlier start couldn't delete, and a previous\ or failed\ nothing can be undone from.
# An update whose version already said it started (ok-<version>) is kept, even if the launch that installed it was
# closed or lost power before it could tidy up: its previous\ is trash, never put back over it. A ready update
# that is already installed (the tidy-up was cut short) is dropped, not installed again or skipped.
function Clear-UpdateTrash([string]$Root) {
    $u = Join-Path $Root 'data\updates'
    $marker = Join-Path $u $UndoMarker
    if (Test-Path -LiteralPath $marker) {
        $v = ''
        try { $v = ([IO.File]::ReadAllText($marker)).Trim() } catch { }
        if (-not ($v -match '^\d+(\.\d+){1,3}$' -and (Test-Path -LiteralPath (Join-Path $u ('ok-' + $v))))) {
            Remove-UpdateFolders $Root @()   # previous\ may still be put back: only old trash goes
            return
        }
        Remove-Item -LiteralPath $marker -Force
    }
    $ready = ''
    try { $ready = [string]([IO.File]::ReadAllText((Join-Path $u 'ready.json')) | ConvertFrom-Json).version } catch { }
    $app = Get-AppVersion $Root
    if ($app -and $ready -match '^\d+(\.\d+){1,3}$' -and ([version]$ready -le [version]$app)) {
        Remove-UpdateFiles $Root $ready $true
    }
    Remove-UpdateFolders $Root @('previous', 'failed', 'db-backup')
}

# Unpacks the release zip without its top folder. A path that could leave the folder stops it; your own files
# (data\, voices\, .env) are never taken from it.
function Expand-UpdateZip([string]$Zip, [string]$Dest) {
    Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
    if (-not (Remove-Tree $Dest)) { throw 'Files from the last update are still in use.' }
    $Dest = (New-Item -ItemType Directory -Path $Dest).FullName.TrimEnd('\')
    $z = [IO.Compression.ZipFile]::OpenRead($Zip)
    try {
        $top = $null
        foreach ($e in $z.Entries) {
            $name = $e.FullName -replace '\\', '/'
            $cut = $name.IndexOf('/')
            if ($cut -lt 1) { throw "The update has a file outside its folder: $name" }
            if ($null -eq $top) { $top = $name.Substring(0, $cut) }
            if ($name.Substring(0, $cut) -ne $top) { throw 'The update has more than one top folder.' }
            $rel = $name.Substring($cut + 1)
            if ($rel -eq '' -or $rel.EndsWith('/')) { continue }
            # "..", ".", names Windows would trim, drive letters and rooted paths
            if ($rel.StartsWith('/') -or $name -match ':' -or ('/' + $name + '/') -match '/[^/]*[. ]/') {
                throw "The update has an unsafe path: $name"
            }
            $first = $rel.Split('/')[0]
            if ($first -eq 'data' -or $first -eq 'voices' -or $rel -eq '.env') { continue }
            $out = [IO.Path]::GetFullPath((Join-Path $Dest ($rel -replace '/', '\')))
            if (-not $out.StartsWith($Dest + '\', [StringComparison]::OrdinalIgnoreCase)) {
                throw "The update has an unsafe path: $name"
            }
            $out = Get-LongPath $out
            [void][IO.Directory]::CreateDirectory($out.Substring(0, $out.LastIndexOf('\')))
            [IO.Compression.ZipFileExtensions]::ExtractToFile($e, $out, $false)
        }
    } finally {
        $z.Dispose()
    }
}

# One rename, all or nothing (Move-Item falls back to moving a folder file by file when it can't rename it).
function Move-Path([string]$From, [string]$To) {
    if (Test-Path -LiteralPath $From -PathType Container) { [IO.Directory]::Move($From, $To) } else { [IO.File]::Move($From, $To) }
}

function Move-AppItems([string]$From, [string]$To, [switch]$InstallerFirst) {
    $items = @(Get-UpdateItems)
    if ($InstallerFirst) { [array]::Reverse($items) }
    foreach ($item in $items) {
        $src = Join-Path $From $item
        if (-not (Test-Path -LiteralPath $src)) { continue }
        $dst = Join-Path $To $item
        if (Test-Path -LiteralPath $dst) { throw "$dst is in the way." }
        [void](New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dst))
        Move-Path $src $dst
    }
}

# Puts back the version in data\updates\previous, only while can-undo says it is one. What it replaces goes to
# data\updates\failed first. An item that can't move (a file held open) is skipped and previous\ is kept, so the next
# start finishes the job; returns $false. The databases go back too, last: the new version may have changed them
# before the power went, and the version put back can't be trusted with a newer one.
function Restore-AppFiles([string]$Root) {
    $u = Join-Path $Root 'data\updates'
    if (-not (Test-Path -LiteralPath (Join-Path $u $UndoMarker))) { return $true }   # nothing that may be put back
    $prev = Join-Path $u 'previous'
    $failed = Join-Path $u 'failed'
    $whole = $true
    foreach ($item in Get-UpdateItems) {
        $old = Join-Path $prev $item
        if (-not (Test-Path -LiteralPath $old)) { continue }
        try {
            $cur = Join-Path $Root $item
            if (Test-Path -LiteralPath $cur) {
                $away = Join-Path $failed $item
                [void](Remove-Tree $away)
                [void](New-Item -ItemType Directory -Force -Path (Split-Path -Parent $away))
                Move-Path $cur $away
            }
            Move-Path $old $cur
        } catch {
            $whole = $false
        }
    }
    if ($whole) {
        try { Restore-Databases $Root } catch { $whole = $false }   # held open: can-undo and db-backup stay too
    }
    if ($whole) { Remove-PreviousVersion $Root }
    return $whole
}

function Restore-Databases([string]$Root) {
    $backup = Join-Path $Root 'data\updates\db-backup'
    if (-not (Test-Path -LiteralPath $backup)) { return }
    $data = Join-Path $Root 'data'
    Get-ChildItem -LiteralPath $backup -File | Where-Object { $_.Name -match '\.db$' } | ForEach-Object {
        foreach ($sfx in @('-wal', '-shm')) {
            $side = Join-Path $data ($_.Name + $sfx)
            if (Test-Path -LiteralPath $side) { Remove-Item -LiteralPath $side -Force -ErrorAction Stop }
        }
    }
    Get-ChildItem -LiteralPath $backup -File | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $data -Force -ErrorAction Stop }
}

# An install or undo that was cut short (the power went, a file was held open) left can-undo and previous\.
function Test-RestoreNeeded([string]$Root) {
    $u = Join-Path $Root 'data\updates'
    return (Test-Path -LiteralPath (Join-Path $u $UndoMarker)) -and (Test-Path -LiteralPath (Join-Path $u 'previous'))
}

# Installs data\updates\<version>.zip after $Python (the version installed now) checks it again. Returns the
# version. Your databases are copied first; on any failure the files in use before are put back.
# Free space on the app folder's drive, or $null when Windows can't say (a network share).
function Get-FreeBytes([string]$Path) {
    try { return (New-Object IO.DriveInfo ([IO.Path]::GetPathRoot($Path))).AvailableFreeSpace } catch { return $null }
}
function Install-StagedUpdate([string]$Root, [string]$Python) {
    $script:UpdateWaits = $false
    $u = Join-Path $Root 'data\updates'
    $ready = [IO.File]::ReadAllText((Join-Path $u 'ready.json')) | ConvertFrom-Json
    $version = [string]$ready.version
    if ($version -notmatch '^\d+(\.\d+){1,3}$') { throw 'The update has no version.' }
    # only the databases in <app>\data are copied below, so a data folder elsewhere could not be put back
    if (Get-CustomDataDir $Root) { throw 'Your data folder is set in .env, so this update has to be installed by hand.' }
    $whole = Restore-AppFiles $Root   # an install cut short
    Clear-UpdateTrash $Root
    if (-not $whole -or (Test-Path -LiteralPath (Join-Path $u 'previous'))) {
        throw 'Files from the last update are still in use.'
    }
    if (-not (Test-Path -LiteralPath (Join-Path $u 'ready.json'))) { return $null }   # already installed: dropped above
    # room for the unpacked update and the database copy, checked before anything stops or moves: short of it, the
    # update waits (it isn't skipped) and installs at a later start, once there's room
    $need = 3 * (Get-Item -LiteralPath (Join-Path $u ($version + '.zip'))).Length
    Get-ChildItem -LiteralPath (Join-Path $Root 'data') -File | Where-Object { $_.Name -match '\.db(-wal|-shm)?$' } |
        ForEach-Object { $need += $_.Length }
    $free = Get-FreeBytes $Root
    if ($null -ne $free -and $free -lt $need) {
        $script:UpdateWaits = $true
        throw ('There is not enough free disk space to install it (about {0} MB needed, {1} MB free). It stays ready and installs at a later start, once there is room.' -f [math]::Ceiling($need / 1MB), [math]::Floor($free / 1MB))
    }
    Stop-AppProcesses $Root
    $ok = Join-Path $u ('ok-' + $version)
    if (Test-Path -LiteralPath $ok) { Remove-Item -LiteralPath $ok -Force }
    Push-Location -LiteralPath $Root
    try { $check = Get-ProgramOutput $Python @('-m', $LIVE_NAMES.Module, 'updates', 'verify') } finally { Pop-Location }
    if ($check.Code -ne 0) { throw "The downloaded update didn't pass its check: $($check.Text)" }

    $backup = Join-Path $u 'db-backup'
    if (Test-Path -LiteralPath $backup) { Remove-Item -LiteralPath $backup -Recurse -Force }
    [void](New-Item -ItemType Directory -Path $backup)
    Get-ChildItem -LiteralPath (Join-Path $Root 'data') -File | Where-Object { $_.Name -match '\.db(-wal|-shm)?$' } |
        ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $backup }

    $stage = Join-Path $u 'staging'
    Expand-UpdateZip (Join-Path $u ($version + '.zip')) $stage
    foreach ($need in @($RuntimePython, ($LIVE_NAMES.Module + '\__init__.py'), $ManifestName, 'installer\launch.ps1')) {
        if (-not (Test-Path -LiteralPath (Join-Path $stage $need))) { throw "The update has no $need." }
    }
    try {
        [IO.File]::WriteAllText((Join-Path $u $UndoMarker), $version)   # from here previous\ is what gets put back
        Move-AppItems $Root (Join-Path $u 'previous')
        Move-AppItems $stage $Root -InstallerFirst
        foreach ($keep in @('terms-accepted.txt', 'last-run.txt')) {   # written here, not shipped
            $old = Join-Path $u ('previous\installer\' + $keep)
            $new = Join-Path $Root ('installer\' + $keep)
            if (Test-Path -LiteralPath $old) { Copy-Item -LiteralPath $old -Destination $new -Force }
        }
    } catch {
        [void](Restore-AppFiles $Root)
        throw
    }
    return $version
}

function Remove-UpdateFiles([string]$Root, [string]$Version, [bool]$KeepPrevious = $false) {
    $u = Join-Path $Root 'data\updates'
    if (-not $KeepPrevious) { Remove-PreviousVersion $Root }
    Remove-UpdateFolders $Root @('staging')
    foreach ($name in @(($Version + '.zip'), 'update.json', 'update.json.sig', 'approved', ('ok-' + $Version), 'ready.json')) {
        $p = Join-Path $u $name
        if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue }
    }
}

# The app never offers a version listed in data\updates\skipped.json again.
function Add-SkippedVersion([string]$Root, [string]$Version) {
    $skippedFile = Join-Path $Root 'data\updates\skipped.json'
    $skipped = New-Object System.Collections.Generic.List[string]
    if (Test-Path -LiteralPath $skippedFile) {
        try { foreach ($v in @([IO.File]::ReadAllText($skippedFile) | ConvertFrom-Json)) { $skipped.Add([string]$v) } } catch { }
    }
    if (-not $skipped.Contains($Version)) { $skipped.Add($Version) }
    [IO.File]::WriteAllText($skippedFile, (ConvertTo-Json -InputObject ([string[]]$skipped.ToArray())),
                            (New-Object Text.UTF8Encoding($false)))
}

# The new version never said it started: the old files and databases go back, and this version is skipped.
# $false when a file couldn't move back (still in use): the app must not start on that mix; the next start finishes.
function Undo-StagedUpdate([string]$Root, [string]$Version) {
    Stop-AppProcesses $Root
    $whole = Restore-AppFiles $Root
    Add-SkippedVersion $Root $Version
    Remove-UpdateFiles $Root $Version (-not $whole)
    return $whole
}

# An update that was ready but couldn't be installed: it is skipped and its files go, so the same zip isn't
# downloaded again every day. What can still be undone stays for the next start.
function Skip-StagedUpdate([string]$Root) {
    $u = Join-Path $Root 'data\updates'
    $version = ''
    try { $version = [string]([IO.File]::ReadAllText((Join-Path $u 'ready.json')) | ConvertFrom-Json).version } catch { }
    if ($version -match '^\d+(\.\d+){1,3}$') {
        Add-SkippedVersion $Root $version
        Remove-UpdateFiles $Root $version $true
    }
    foreach ($name in @('ready.json', 'approved')) {
        Remove-Item -LiteralPath (Join-Path $u $name) -Force -ErrorAction SilentlyContinue
    }
}
