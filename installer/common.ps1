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
$AppModel = 'tactwell'       # the name the app asks Ollama for (0.1.3 and earlier: 'basil')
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

# ---- Updates: the app downloads and checks them (python -m basil updates); launch.ps1 installs them --------------
# What an update replaces: all the zip ships that the app runs or reads. Your data\, .env, voices\ and your own files
# in config\ are never part of it. The installer already on the PC installs the next version, so what this list
# leaves out stays old one release longer.
function Get-UpdateItems {
    return @('runtime', $LIVE_NAMES.Module, ($LIVE_NAMES.DashboardDir + '\dist'), 'installer', 'licenses', 'scripts',
             'config\ollama', '.env.example', 'SECURITY.md',
             $ManifestName, 'BUILD-INFO.json', "Start $AppName.cmd", "Install $AppName.cmd")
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

function Remove-PreviousVersion([string]$Root) {
    Remove-Item -LiteralPath (Join-Path $Root "data\updates\$UndoMarker") -Force -ErrorAction SilentlyContinue
    Remove-UpdateFolders $Root @('previous', 'failed')
}

# Run at every start: trash an earlier start couldn't delete, and a previous\ or failed\ nothing can be undone from.
function Clear-UpdateTrash([string]$Root) {
    $old = @('previous', 'failed')
    if (Test-Path -LiteralPath (Join-Path $Root "data\updates\$UndoMarker")) { $old = @() }
    Remove-UpdateFolders $Root $old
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

function Move-AppItems([string]$From, [string]$To) {
    foreach ($item in Get-UpdateItems) {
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
# start finishes the job; returns $false.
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
    if ($whole) { Remove-PreviousVersion $Root }
    return $whole
}

# An install or undo that was cut short (the power went, a file was held open) left can-undo and previous\.
function Test-RestoreNeeded([string]$Root) {
    $u = Join-Path $Root 'data\updates'
    return (Test-Path -LiteralPath (Join-Path $u $UndoMarker)) -and (Test-Path -LiteralPath (Join-Path $u 'previous'))
}

# Installs data\updates\<version>.zip after $Python (the version installed now) checks it again. Returns the
# version. Your databases are copied first; on any failure the files in use before are put back.
function Install-StagedUpdate([string]$Root, [string]$Python) {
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
        Move-AppItems $stage $Root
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
    Remove-UpdateFolders $Root @('staging', 'db-backup')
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
    $u = Join-Path $Root 'data\updates'
    Stop-AppProcesses $Root
    $whole = Restore-AppFiles $Root
    $backup = Join-Path $u 'db-backup'
    if (Test-Path -LiteralPath $backup) {
        $data = Join-Path $Root 'data'
        Get-ChildItem -LiteralPath $backup -File | Where-Object { $_.Name -match '\.db$' } | ForEach-Object {
            foreach ($sfx in @('-wal', '-shm')) {
                $side = Join-Path $data ($_.Name + $sfx)
                if (Test-Path -LiteralPath $side) { Remove-Item -LiteralPath $side -Force }
            }
        }
        Get-ChildItem -LiteralPath $backup -File | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $data -Force }
    }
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
