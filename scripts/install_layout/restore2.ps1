<#
.SYNOPSIS
  Puts a backup made by backup2.ps1 (or the D11-29 backup.ps1) back into a fresh install.
  D12-2: the D11-29 restore.ps1 changed to follow LAYOUT.md.

.DESCRIPTION
  Before writing anything it checks, in this order: the app is not running; the zip matches its .sha256
  file; manifest.json is ours and lists exactly the files in the zip; every file's size and sha256 match;
  no path is unsafe (.., absolute, a drive letter, a backslash) or outside the folders in backup-map2.json;
  this folder is an install (app/VERSION exists); the backup's app version is the same as this install's
  (a different version is refused unless you add -AllowVersionMismatch); and no file it would write already
  exists here with different content (it restores only into a fresh install and never overwrites your data).

  Then it writes each file (to a temporary name first, then renamed) and merges .env: it fills in only names
  that are missing or empty here, never changes a value you already have, and never writes a value that the
  backup left out. Last, it writes restore-report-<date>-<time>.txt in the install folder, with relative paths
  and key names only (no key values).

  Layout (LAYOUT.md): files go beside app (data, voices, .env), or inside app on an install that has not had a
  safe update yet. If user data is in both places it stops and writes nothing (exit 7).

  powershell -NoProfile -File .\restore.ps1 -Backup D:\MyBackups\user-data-backup-20261210-090000.zip
  powershell -NoProfile -File .\restore.ps1 -Backup <zip> -AllowVersionMismatch

  Exit codes: 0 restored, 1 some files could not be written, 2 app is running, 3 different app version,
  4 backup damaged or unsafe, 5 this install already has different user data, 6 zip, checksum file, map or
  app/VERSION not found, 7 user data is in two places.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Backup,
    [string]$Root = (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)),
    [switch]$AllowVersionMismatch,
    [string]$MapFile = (Join-Path $PSScriptRoot 'backup-map2.json')
)

# BEGIN NAME
$AppName = 'Tactwell'
# END NAME
# BEGIN LIVE_NAMES
$AppPort = 8765
# END LIVE_NAMES

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

# ---- Seams (the tests mock these) -------------------------------------------------------------------------------
function Show-RsLine([string]$Text) { Write-Host $Text }
function Get-RsStamp { Get-Date -Format 'yyyyMMdd-HHmmss' }
function Test-RsAppRunning {
    try {
        [void](Invoke-RestMethod -Uri ("http://127.0.0.1:{0}/health" -f $AppPort) -TimeoutSec 2)
        return $true
    } catch {
        return $false
    }
}

# ---- Helpers (same rules as backup.ps1) ---------------------------------------------------------------------------
function Test-RsSafeRel([string]$Rel) {
    $parts = $Rel.Split('/')
    return -not ($Rel.StartsWith('/') -or $Rel.Contains('\') -or $Rel.Contains(':') -or
        ($parts -contains '..') -or ($parts -contains '.') -or ($parts -contains ''))
}

function Get-RsMap([string]$Path) {
    $map = [System.IO.File]::ReadAllText($Path) | ConvertFrom-Json
    $seen = @{}
    foreach ($c in $map.categories) {
        if ($seen.ContainsKey([string]$c.id)) { throw ('duplicate category ' + $c.id) }
        $seen[[string]$c.id] = $true
        foreach ($p in $c.paths) {
            if (-not (Test-RsSafeRel ([string]$p))) { throw ('unsafe path in backup map: ' + $p) }
            if (@($map.user_roots) -notcontains ([string]$p).Split('/')[0]) { throw ('path outside the user data in backup map: ' + $p) }
        }
    }
    foreach ($u in $map.user_roots) {
        if (-not (Test-RsSafeRel ([string]$u)) -or ([string]$u).Contains('/')) { throw ('unsafe user root in backup map: ' + $u) }
    }
    $lp = [string]$map.legacy_prefix
    if (-not ($lp.EndsWith('/') -and (Test-RsSafeRel $lp.Substring(0, [Math]::Max(0, $lp.Length - 1))))) { throw ('unsafe legacy prefix in backup map: ' + $lp) }
    if (-not (Test-RsSafeRel ([string]$map.version_file))) { throw ('unsafe path in backup map: ' + $map.version_file) }
    return $map
}

function Test-RsAllowed([string]$Rel, $Map) {
    foreach ($c in $Map.categories) {
        foreach ($p in $c.paths) {
            if ($Rel -ceq [string]$p -or $Rel.StartsWith(([string]$p) + '/', [System.StringComparison]::Ordinal)) { return $true }
        }
    }
    return $false
}

function Get-RsSha([byte[]]$Bytes) {
    $h = [System.Security.Cryptography.SHA256]::Create()
    try { $d = $h.ComputeHash($Bytes) } finally { $h.Dispose() }
    return ([System.BitConverter]::ToString($d) -replace '-', '').ToLowerInvariant()
}

function Test-RsLink([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($null -eq $item) { return $false }
    return [bool]($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint)
}

function Test-RsLinkOnPath([string]$Root, [string]$Rel) {
    $cur = $Root
    foreach ($part in $Rel.Split('/')) {
        $cur = Join-Path $cur $part
        if (Test-RsLink $cur) { return $true }
    }
    return $false
}

function Get-RsVersion([string]$Root, $Map) {
    $p = Join-Path $Root (([string]$Map.version_file) -replace '/', '\')
    if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { return $null }
    if (Test-RsLink $p) { return $null }
    $v = ([System.IO.File]::ReadAllText($p)).Trim()
    if ($v -eq '') { return $null }
    return $v
}

# ---- .env merge ---------------------------------------------------------------------------------------------------
$EnvLine = '^\s*(export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$'

# ---- Layout (LAYOUT.md): user data beside app, or inside app before the first safe update -----------------------
function Get-RsLayout([string]$Root, $Map) {
    $new = $false
    $old = New-Object System.Collections.ArrayList
    foreach ($u in $Map.user_roots) {
        if (Test-Path -LiteralPath (Join-Path $Root ([string]$u))) { $new = $true }
        $legacy = ([string]$Map.legacy_prefix) + [string]$u
        if (Test-Path -LiteralPath (Join-Path $Root ($legacy -replace '/', '\'))) { [void]$old.Add($legacy) }
    }
    if ($new -and $old.Count -gt 0) { $kind = 'mixed' }
    elseif ($new) { $kind = 'new' }
    elseif ($old.Count -gt 0) { $kind = 'old' }
    else { $kind = 'none' }
    return @{ Kind = $kind; Old = @($old) }
}

function Get-RsOnDisk([string]$Rel, [string]$Kind, $Map) {
    if ($Kind -ceq 'old') { return ([string]$Map.legacy_prefix) + $Rel }
    return $Rel
}

function Get-RsLayoutWords([string]$Kind) {
    switch ($Kind) {
        'new' { return 'user data beside app' }
        'old' { return 'user data inside app (no safe update yet)' }
        default { return 'no user data yet' }
    }
}

function Get-RsEnvValues([string]$Text) {
    $vals = [ordered]@{}
    foreach ($line in ($Text -split "`r?`n")) {
        $m = [regex]::Match($line, $EnvLine)
        if ($m.Success) { $vals[$m.Groups[2].Value] = $m.Groups[3].Value.Trim() }
    }
    return $vals
}

# Fills names that are missing or empty here; never changes a value this install already has.
function Merge-RsEnv([string]$Target, [string]$FromBackup, [System.Collections.ArrayList]$Done) {
    $nl = "`n"
    if ($Target.Contains("`r`n")) { $nl = "`r`n" }
    $have = Get-RsEnvValues $Target
    $lines = New-Object System.Collections.ArrayList
    foreach ($l in ($Target -split "`r?`n")) { [void]$lines.Add($l) }
    if ($lines.Count -gt 0 -and $lines[$lines.Count - 1] -eq '') { $lines.RemoveAt($lines.Count - 1) }
    $want = Get-RsEnvValues $FromBackup
    foreach ($k in $want.Keys) {
        $v = [string]$want[$k]
        if ($v -eq '') { continue }
        if ($have.Contains($k) -and [string]$have[$k] -ne '') { continue }
        $hit = $false
        for ($i = 0; $i -lt $lines.Count; $i++) {
            $m = [regex]::Match([string]$lines[$i], $EnvLine)
            if ($m.Success -and $m.Groups[2].Value -ceq $k) {
                $lines[$i] = $m.Groups[1].Value + $k + '=' + $v
                $hit = $true
                break
            }
        }
        if (-not $hit) { [void]$lines.Add($k + '=' + $v) }
        [void]$Done.Add($k)
    }
    return (($lines -join $nl) + $nl)
}

# ---- Read and check the zip -----------------------------------------------------------------------------------------
# Returns @{ Manifest; Data } or @{ Kind = 'damaged' or 'unsafe'; Detail }.
function Read-RsBackup([string]$ZipPath) {
    try { $zip = [System.IO.Compression.ZipFile]::OpenRead($ZipPath) } catch { return @{ Kind = 'damaged'; Detail = 'not a zip' } }
    try {
        $byName = @{}
        foreach ($e in $zip.Entries) {
            $n = [string]$e.FullName
            if ($n -ceq 'manifest.json') { $byName[$n] = $e; continue }
            if (-not $n.StartsWith('files/', [System.StringComparison]::Ordinal) -or
                -not (Test-RsSafeRel $n.Substring(6))) { return @{ Kind = 'unsafe'; Detail = $n } }
            $byName[$n] = $e
        }
        if (-not $byName.ContainsKey('manifest.json')) { return @{ Kind = 'damaged'; Detail = 'no manifest.json' } }
        try {
            $m = (New-Object System.Text.UTF8Encoding($false)).GetString((Read-RsEntry $byName['manifest.json'])).TrimStart([char]0xFEFF) | ConvertFrom-Json
        } catch { return @{ Kind = 'damaged'; Detail = 'manifest.json is not valid' } }
        if ($m.format -ne 1 -or [string]$m.kind -cne 'user-data-backup' -or $null -eq $m.files) {
            return @{ Kind = 'damaged'; Detail = 'unknown manifest format' }
        }
        $listed = @{}
        foreach ($f in @($m.files)) {
            $rel = [string]$f.path
            if (-not (Test-RsSafeRel $rel)) { return @{ Kind = 'unsafe'; Detail = $rel } }
            if ($listed.ContainsKey($rel)) { return @{ Kind = 'damaged'; Detail = ('listed twice: ' + $rel) } }
            $listed[$rel] = $f
        }
        foreach ($n in $byName.Keys) {
            if ($n -ceq 'manifest.json') { continue }
            if (-not $listed.ContainsKey($n.Substring(6))) { return @{ Kind = 'damaged'; Detail = ('manifest and zip disagree: ' + $n.Substring(6)) } }
        }
        $data = @{}
        foreach ($rel in $listed.Keys) {
            if (-not $byName.ContainsKey('files/' + $rel)) { return @{ Kind = 'damaged'; Detail = ('manifest and zip disagree: ' + $rel) } }
            $e = $byName['files/' + $rel]
            if ([long]$e.Length -ne [long]$listed[$rel].size) { return @{ Kind = 'damaged'; Detail = ('wrong size: ' + $rel) } }
            $bytes = Read-RsEntry $e
            if ((Get-RsSha $bytes) -cne [string]$listed[$rel].sha256) { return @{ Kind = 'damaged'; Detail = ('checksum mismatch: ' + $rel) } }
            $data[$rel] = $bytes
        }
        return @{ Manifest = $m; Data = $data }
    } finally { $zip.Dispose() }
}

function Read-RsEntry($Entry) {
    $s = $Entry.Open()
    $ms = New-Object System.IO.MemoryStream
    try { $s.CopyTo($ms) } finally { $s.Dispose() }
    return ,$ms.ToArray()
}

# ---- Run ----------------------------------------------------------------------------------------------------------
function Invoke-RsRestore([string]$ZipPath, [string]$Root, $Map, [bool]$AllowMismatch) {
    if (Test-RsAppRunning) {
        Show-RsLine ('{0} is running. Close it first, then run this again. Nothing was restored.' -f $AppName)
        return 2
    }
    if (-not (Test-Path -LiteralPath $ZipPath -PathType Leaf)) {
        Show-RsLine ('Backup not found: {0}' -f $ZipPath)
        return 6
    }
    $sumFile = $ZipPath + '.sha256'
    if (-not (Test-Path -LiteralPath $sumFile -PathType Leaf)) {
        Show-RsLine ('Checksum file not found: {0}. Keep it next to the zip. Nothing was restored.' -f $sumFile)
        return 6
    }
    $want = @(([System.IO.File]::ReadAllText($sumFile)).Trim() -split '\s+')[0].ToLowerInvariant()
    if ((Get-RsSha ([System.IO.File]::ReadAllBytes($ZipPath))) -cne $want) {
        Show-RsLine 'The zip does not match its checksum file. It may be damaged. Nothing was restored.'
        return 4
    }
    $read = Read-RsBackup $ZipPath
    if ($read.ContainsKey('Kind')) {
        if ($read.Kind -eq 'unsafe') {
            Show-RsLine ('The backup holds an unsafe path ({0}). Nothing was restored.' -f $read.Detail)
        } else {
            Show-RsLine ('The backup is damaged or not one of ours ({0}). Nothing was restored.' -f $read.Detail)
        }
        return 4
    }
    $m = $read.Manifest
    $data = $read.Data
    foreach ($rel in $data.Keys) {
        if (-not (Test-RsAllowed $rel $Map)) {
            Show-RsLine ('The backup holds an unsafe path ({0}). Nothing was restored.' -f $rel)
            return 4
        }
    }
    $here = Get-RsVersion $Root $Map
    if ($null -eq $here) {
        Show-RsLine 'No app/VERSION here, so this does not look like an install folder. Nothing was restored.'
        return 6
    }
    $lay = Get-RsLayout $Root $Map
    if ($lay.Kind -ceq 'mixed') {
        Show-RsLine ("User data is in two places: beside app and inside app ({0}). It isn't clear which copy the app uses, so nothing was {1}. Don't delete either copy. Make a diagnostics bundle and ask for help." -f (@($lay.Old) -join ', '), 'restored')
        return 7
    }
    $target = 'new'
    if ($lay.Kind -ceq 'old') { $target = 'old' }
    $from = [string]$m.app_version
    $notes = New-Object System.Collections.ArrayList
    if ($from -cne $here) {
        if (-not $AllowMismatch) {
            Show-RsLine ('This backup is from version {0}, but this install is version {1}. Nothing was restored. To restore anyway, run again with -AllowVersionMismatch.' -f $from, $here)
            return 3
        }
        [void]$notes.Add(('Version {0} backup going into version {1}, because you asked (-AllowVersionMismatch).' -f $from, $here))
    }
    # Fresh-install check, before anything is written.
    $rels = @($data.Keys | Sort-Object -CaseSensitive)
    $clash = New-Object System.Collections.ArrayList
    $same = @{}
    foreach ($rel in $rels) {
        $disk = Get-RsOnDisk $rel $target $Map
        $full = Join-Path $Root ($disk -replace '/', '\')
        if (Test-RsLinkOnPath $Root $disk) {
            Show-RsLine ('The backup holds an unsafe path ({0}). Nothing was restored.' -f ($rel + ': a link in the install folder'))
            return 4
        }
        if ($rel -ceq '.env' -or -not (Test-Path -LiteralPath $full)) { continue }
        if ((Get-RsSha ([System.IO.File]::ReadAllBytes($full))) -ceq (Get-RsSha $data[$rel])) { $same[$rel] = $true }
        else { [void]$clash.Add($disk) }
    }
    if ($clash.Count -gt 0) {
        $shown = (@($clash)[0..([Math]::Min(5, $clash.Count) - 1)] -join ', ')
        if ($clash.Count -gt 5) { $shown += (' and {0} more' -f ($clash.Count - 5)) }
        foreach ($n in $notes) { Show-RsLine $n }
        Show-RsLine ('This install already has different user data ({0}). Restore only into a fresh install. Nothing was restored.' -f $shown)
        return 5
    }
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    $report = New-Object System.Collections.ArrayList
    $restored = 0
    $failed = 0
    foreach ($rel in $rels) {
        $disk = Get-RsOnDisk $rel $target $Map
        $full = Join-Path $Root ($disk -replace '/', '\')
        $bytes = [byte[]]$data[$rel]
        try {
            if ($rel -ceq '.env') {
                $text = $utf8.GetString($bytes).TrimStart([char]0xFEFF)
                $names = New-Object System.Collections.ArrayList
                $old = ''
                if (Test-Path -LiteralPath $full) { $old = $utf8.GetString([System.IO.File]::ReadAllBytes($full)).TrimStart([char]0xFEFF) }
                if ($old -ne '') {
                    $new = Merge-RsEnv $old $text $names
                } else {
                    $new = $text
                    $vals = Get-RsEnvValues $text
                    foreach ($k in $vals.Keys) { if ([string]$vals[$k] -ne '') { [void]$names.Add($k) } }
                }
                foreach ($n in $names) { [void]$report.Add(('.env: set {0}' -f $n)) }
                if ($names.Count -gt 0 -or $old -eq '') {
                    $tmp = $full + '.restore-tmp'
                    [System.IO.File]::WriteAllBytes($tmp, $utf8.GetBytes($new))
                    if (Test-Path -LiteralPath $full) { [System.IO.File]::Replace($tmp, $full, $null) }
                    else { [System.IO.File]::Move($tmp, $full) }
                    $restored++
                    [void]$report.Add(('restored file  {0}  (merged)' -f $disk))
                }
                continue
            }
            if ($same.ContainsKey($rel)) {
                [void]$report.Add(('same     file  {0}' -f $disk))
                continue
            }
            [void](New-Item -ItemType Directory -Path (Split-Path -Parent $full) -Force)
            $tmp = $full + '.restore-tmp'
            $fs = [System.IO.File]::Open($tmp, [System.IO.FileMode]::CreateNew)
            try { $fs.Write($bytes, 0, $bytes.Length) } finally { $fs.Dispose() }
            [System.IO.File]::Move($tmp, $full)
            $restored++
            [void]$report.Add(('restored file  {0}  {1} bytes' -f $disk, $bytes.Length))
        } catch {
            $failed++
            [void]$report.Add(('FAILED   file  {0}  ({1})' -f $disk, $_.Exception.GetType().Name))
        }
    }
    if (@($m.left_out).Count -gt 0) {
        [void]$notes.Add(('These keys were not in the backup; add them again in settings: {0}' -f (@($m.left_out) -join ', ')))
    }
    $stamp = Get-RsStamp
    $summary = 'Restored {0} file(s); {1} already matched; {2} failed.' -f $restored, $same.Count, $failed
    $layLine = 'Layout: {0}' -f (Get-RsLayoutWords $target)
    $head = @(('Restore report {0}' -f $stamp), ('From version {0} into version {1}' -f $from, $here), $layLine, $summary, '')
    $lines = $head + @($report) + @($notes)
    $out = Join-Path $Root ('restore-report-{0}.txt' -f $stamp)
    [System.IO.File]::WriteAllText($out, (($lines -join "`r`n") + "`r`n"), $utf8)
    foreach ($n in $notes) { Show-RsLine $n }
    Show-RsLine $layLine
    Show-RsLine $summary
    Show-RsLine ('Report: {0}' -f $out)
    if ($failed -gt 0) { return 1 }
    return 0
}

if ($MyInvocation.InvocationName -ne '.') {
    try {
        $map = Get-RsMap $MapFile
    } catch {
        Show-RsLine ('The backup map could not be used: {0}. Nothing was restored.' -f $_.Exception.Message)
        exit 6
    }
    exit (Invoke-RsRestore $Backup $Root $map $AllowVersionMismatch.IsPresent)
}
