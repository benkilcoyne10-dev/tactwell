<#
.SYNOPSIS
  Saves your user data (settings, memory, reminders, voices) into one zip, with a manifest and a checksum.
  D12-2: the D11-29 backup.ps1 changed to follow LAYOUT.md.

.DESCRIPTION
  Reads backup-map2.json (next to this script) for what to save, as paths under the install folder (the
  folder that holds app). Writes user-data-backup-<date>-<time>.zip and, beside it, a .sha256 file with the
  zip's checksum. Inside the zip, manifest.json lists the app version, the categories, and every file with
  its size and sha256; the files sit under files/ with forward slashes.

  Key values in .env (names with KEY, TOKEN, SECRET, PASSWORD and the like) are left out, and their names are
  listed in the manifest, unless you add -IncludeKeys. Then the zip holds your keys: keep it private.

  It refuses to run while the app is answering on this PC. It never follows a link or junction (links are
  reported as skipped), never overwrites a file, and changes nothing in the install folder except adding the
  backups folder. It sends nothing anywhere.

  Layout (LAYOUT.md): user data is read from beside app (data, voices, .env), or from inside app on an install
  that has not had a safe update yet. Paths in the zip are always written the new way. If user data is in both
  places it stops and saves nothing (exit 7).

  powershell -NoProfile -File .\backup.ps1
  powershell -NoProfile -File .\backup.ps1 -OutDir D:\MyBackups
  powershell -NoProfile -File .\backup.ps1 -IncludeKeys

  Exit codes: 0 saved, 1 saved but some files could not be read, 2 app is running, 4 backup map or
  app/VERSION missing or unsafe, 5 nothing to back up, 6 the zip already exists, 7 user data is in two places.
#>
[CmdletBinding()]
param(
    [string]$Root = (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)),
    [string]$OutDir = '',
    [switch]$IncludeKeys,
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
function Show-BkLine([string]$Text) { Write-Host $Text }
function Get-BkStamp { Get-Date -Format 'yyyyMMdd-HHmmss' }
function Get-BkUtc { (Get-Date).ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'") }
function Test-BkAppRunning {
    try {
        [void](Invoke-RestMethod -Uri ("http://127.0.0.1:{0}/health" -f $AppPort) -TimeoutSec 2)
        return $true
    } catch {
        return $false
    }
}

# ---- Shared helpers (restore.ps1 has its own copies, so each script stands alone) --------------------------------
function Test-BkSafeRel([string]$Rel) {
    $parts = $Rel.Split('/')
    return -not ($Rel.StartsWith('/') -or $Rel.Contains('\') -or $Rel.Contains(':') -or
        ($parts -contains '..') -or ($parts -contains '.') -or ($parts -contains ''))
}

function Get-BkMap([string]$Path) {
    $map = [System.IO.File]::ReadAllText($Path) | ConvertFrom-Json
    $seen = @{}
    foreach ($c in $map.categories) {
        if ($seen.ContainsKey([string]$c.id)) { throw ('duplicate category ' + $c.id) }
        $seen[[string]$c.id] = $true
        foreach ($p in $c.paths) {
            if (-not (Test-BkSafeRel ([string]$p))) { throw ('unsafe path in backup map: ' + $p) }
            if (@($map.user_roots) -notcontains ([string]$p).Split('/')[0]) { throw ('path outside the user data in backup map: ' + $p) }
        }
    }
    foreach ($u in $map.user_roots) {
        if (-not (Test-BkSafeRel ([string]$u)) -or ([string]$u).Contains('/')) { throw ('unsafe user root in backup map: ' + $u) }
    }
    $lp = [string]$map.legacy_prefix
    if (-not ($lp.EndsWith('/') -and (Test-BkSafeRel $lp.Substring(0, [Math]::Max(0, $lp.Length - 1))))) { throw ('unsafe legacy prefix in backup map: ' + $lp) }
    if (-not (Test-BkSafeRel ([string]$map.version_file))) { throw ('unsafe path in backup map: ' + $map.version_file) }
    return $map
}

function Get-BkSha([byte[]]$Bytes) {
    $h = [System.Security.Cryptography.SHA256]::Create()
    try { $d = $h.ComputeHash($Bytes) } finally { $h.Dispose() }
    return ([System.BitConverter]::ToString($d) -replace '-', '').ToLowerInvariant()
}

function Test-BkLink([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($null -eq $item) { return $false }
    return [bool]($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint)
}

function Test-BkLinkOnPath([string]$Root, [string]$Rel) {
    $cur = $Root
    foreach ($part in $Rel.Split('/')) {
        $cur = Join-Path $cur $part
        if (Test-BkLink $cur) { return $true }
    }
    return $false
}

function Get-BkVersion([string]$Root, $Map) {
    $p = Join-Path $Root (([string]$Map.version_file) -replace '/', '\')
    if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { return $null }
    if (Test-BkLink $p) { return $null }
    $v = ([System.IO.File]::ReadAllText($p)).Trim()
    if ($v -eq '') { return $null }
    return $v
}

# ---- Layout (LAYOUT.md): user data beside app, or inside app before the first safe update -----------------------
function Get-BkLayout([string]$Root, $Map) {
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

function Get-BkOnDisk([string]$Rel, [string]$Kind, $Map) {
    if ($Kind -ceq 'old') { return ([string]$Map.legacy_prefix) + $Rel }
    return $Rel
}

function Get-BkLayoutWords([string]$Kind) {
    switch ($Kind) {
        'new' { return 'user data beside app' }
        'old' { return 'user data inside app (no safe update yet)' }
        default { return 'no user data yet' }
    }
}

# ---- .env: blank the values of secret-looking names -------------------------------------------------------------
function Get-BkBlankedEnv([string]$Text, [string]$SecretNames, [System.Collections.ArrayList]$LeftOut) {
    $nl = "`n"
    if ($Text.Contains("`r`n")) { $nl = "`r`n" }
    $out = New-Object System.Collections.ArrayList
    foreach ($line in ($Text -split "`r?`n")) {
        $m = [regex]::Match($line, '^\s*(export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$')
        if ($m.Success -and ($m.Groups[2].Value -match $SecretNames) -and ($m.Groups[3].Value.Trim() -ne '')) {
            [void]$out.Add($m.Groups[1].Value + $m.Groups[2].Value + '=')
            [void]$LeftOut.Add($m.Groups[2].Value)
        } else {
            [void]$out.Add($line)
        }
    }
    return ($out -join $nl)
}

# ---- Collect ----------------------------------------------------------------------------------------------------
function Add-BkTree([string]$Full, [string]$Rel, [string]$Cat, [System.Collections.ArrayList]$Files,
                    [System.Collections.ArrayList]$Links) {
    foreach ($ch in @(Get-ChildItem -LiteralPath $Full -Force | Sort-Object Name)) {
        $r = $Rel + '/' + $ch.Name
        if ($ch.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
            [void]$Links.Add($r)
        } elseif ($ch.PSIsContainer) {
            Add-BkTree $ch.FullName $r $Cat $Files $Links
        } else {
            [void]$Files.Add(@{ Rel = $r; Cat = $Cat; Full = $ch.FullName })
        }
    }
}

function Get-BkFiles([string]$Root, $Map, [string]$Kind, [System.Collections.ArrayList]$Links) {
    $files = New-Object System.Collections.ArrayList
    foreach ($c in $Map.categories) {
        foreach ($rel in $c.paths) {
            $disk = Get-BkOnDisk ([string]$rel) $Kind $Map
            $full = Join-Path $Root ($disk -replace '/', '\')
            if (-not (Test-Path -LiteralPath $full)) { continue }
            if (Test-BkLinkOnPath $Root $disk) { [void]$Links.Add($disk); continue }
            $item = Get-Item -LiteralPath $full -Force
            if ($item.PSIsContainer) {
                Add-BkTree $full ([string]$rel) ([string]$c.id) $files $Links
            } else {
                [void]$files.Add(@{ Rel = [string]$rel; Cat = [string]$c.id; Full = $full })
            }
        }
    }
    return ,@($files | Sort-Object { [string]$_.Rel } -CaseSensitive)
}

# ---- Run --------------------------------------------------------------------------------------------------------
function Invoke-BkBackup([string]$Root, $Map, [string]$OutDir, [bool]$WithKeys) {
    if (Test-BkAppRunning) {
        Show-BkLine ('{0} is running. Close it first, then run this again. Nothing was saved.' -f $AppName)
        return 2
    }
    $version = Get-BkVersion $Root $Map
    if ($null -eq $version) {
        Show-BkLine "Can't tell the app version: app/VERSION is missing. Nothing was saved."
        return 4
    }
    $lay = Get-BkLayout $Root $Map
    if ($lay.Kind -ceq 'mixed') {
        Show-BkLine ("User data is in two places: beside app and inside app ({0}). It isn't clear which copy the app uses, so nothing was {1}. Don't delete either copy. Make a diagnostics bundle and ask for help." -f (@($lay.Old) -join ', '), 'saved')
        return 7
    }
    Show-BkLine ('Layout: {0}' -f (Get-BkLayoutWords $lay.Kind))
    $links = New-Object System.Collections.ArrayList
    $files = Get-BkFiles $Root $Map $lay.Kind $links
    foreach ($l in $links) { Show-BkLine ('skip   link   {0}' -f $l) }
    if ($files.Count -eq 0) {
        Show-BkLine 'Nothing to back up: no settings, memory, reminders or voices were found.'
        return 5
    }
    if ($OutDir -eq '') { $OutDir = Join-Path $Root 'backups' }
    [void](New-Item -ItemType Directory -Path $OutDir -Force)
    $name = 'user-data-backup-{0}.zip' -f (Get-BkStamp)
    $zpath = Join-Path $OutDir $name
    if ((Test-Path -LiteralPath $zpath) -or (Test-Path -LiteralPath ($zpath + '.sha256'))) {
        Show-BkLine ('{0} already exists. Nothing was overwritten.' -f $name)
        return 6
    }
    $entries = New-Object System.Collections.ArrayList
    $leftOut = New-Object System.Collections.ArrayList
    $unreadable = 0
    $total = [long]0
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    foreach ($f in $files) {
        try {
            $bytes = [System.IO.File]::ReadAllBytes($f.Full)
        } catch {
            $unreadable++
            Show-BkLine ('skip   error  {0}' -f $f.Rel)
            continue
        }
        if ($f.Rel -eq '.env' -and -not $WithKeys) {
            $text = $utf8.GetString($bytes).TrimStart([char]0xFEFF)
            $text = Get-BkBlankedEnv $text ([string]$Map.secret_names) $leftOut
            $bytes = $utf8.GetBytes($text)
        }
        [void]$entries.Add(@{ Rel = $f.Rel; Cat = $f.Cat; Bytes = $bytes })
        $total += $bytes.Length
    }
    $list = @($entries | ForEach-Object {
        [ordered]@{ path = $_.Rel; category = $_.Cat; size = $_.Bytes.Length; sha256 = (Get-BkSha $_.Bytes) } })
    $manifest = [ordered]@{
        format = 1
        kind = 'user-data-backup'
        app_version = $version
        created = (Get-BkUtc)
        categories = @($Map.categories | ForEach-Object { [string]$_.id })
        layout = $lay.Kind
        keys_included = $WithKeys
        left_out = @($leftOut)
        files = $list
    }
    $json = ConvertTo-Json -InputObject $manifest -Depth 6
    $tmp = $zpath + '.partial'
    $fs = [System.IO.File]::Open($tmp, [System.IO.FileMode]::CreateNew)
    try {
        $zip = New-Object System.IO.Compression.ZipArchive($fs, [System.IO.Compression.ZipArchiveMode]::Create)
        try {
            $all = @(@{ Name = 'manifest.json'; Bytes = $utf8.GetBytes($json) }) +
                @($entries | ForEach-Object { @{ Name = ('files/' + $_.Rel); Bytes = $_.Bytes } })
            foreach ($e in $all) {
                $entry = $zip.CreateEntry([string]$e.Name, [System.IO.Compression.CompressionLevel]::Optimal)
                $s = $entry.Open()
                try { $s.Write($e.Bytes, 0, $e.Bytes.Length) } finally { $s.Dispose() }
            }
        } finally { $zip.Dispose() }
    } finally { $fs.Dispose() }
    [System.IO.File]::Move($tmp, $zpath)
    $zsum = Get-BkSha ([System.IO.File]::ReadAllBytes($zpath))
    $sumfs = [System.IO.File]::Open($zpath + '.sha256', [System.IO.FileMode]::CreateNew)
    try {
        $b = [System.Text.Encoding]::ASCII.GetBytes(('{0}  {1}' -f $zsum, $name) + "`n")
        $sumfs.Write($b, 0, $b.Length)
    } finally { $sumfs.Dispose() }
    Show-BkLine ('Saved {0} file(s), {1} bytes, to {2}' -f $entries.Count, $total, $zpath)
    Show-BkLine ('Checksum file: {0}' -f ($zpath + '.sha256'))
    if ($leftOut.Count -gt 0) {
        Show-BkLine ('Left out the values of: {0}. Add them again after restoring, or back up with -IncludeKeys.' -f ($leftOut -join ', '))
    }
    if ($WithKeys) { Show-BkLine 'This backup holds your keys. Keep it somewhere private.' }
    if ($unreadable -gt 0) { return 1 }
    return 0
}

if ($MyInvocation.InvocationName -ne '.') {
    try {
        $map = Get-BkMap $MapFile
    } catch {
        Show-BkLine ('The backup map could not be used: {0}. Nothing was saved.' -f $_.Exception.Message)
        exit 4
    }
    exit (Invoke-BkBackup $Root $map $OutDir $IncludeKeys.IsPresent)
}
