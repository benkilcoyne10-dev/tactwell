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

# ---- Free local chat with Ollama --------------------------------------------------------------------------------
$OllamaPage = 'https://ollama.com/download'
$OllamaUrl = 'http://127.0.0.1:11434'
$LocalModel = 'llama3.2'
$AppModel = 'basil'          # the name the app asks Ollama for
$LocalModelSize = 'about 2 GB'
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

function Test-LocalModel {
    try {
        $r = Invoke-RestMethod -Uri ($OllamaUrl + '/api/tags') -TimeoutSec 3 -UseBasicParsing
    } catch {
        return $false
    }
    foreach ($m in @($r.models)) {
        if ($m.name -eq $LocalModel -or $m.name -like ($LocalModel + ':*')) { return $true }
    }
    return $false
}

# OLLAMA_HOST is Ollama's own setting. Unset, or this PC only, is what local chat expects.
function Test-OllamaHostLocal {
    $h = $env:OLLAMA_HOST
    if (-not $h) { return $true }
    return ($h -match '^(https?://)?(127\.0\.0\.1|localhost|\[::1\])(:\d+)?/?$')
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
        return [bool]($r.ok -eq $true)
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
