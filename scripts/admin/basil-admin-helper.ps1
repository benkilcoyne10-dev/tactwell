<#
.SYNOPSIS
    Basil's admin helper: a short, fixed list of administrator actions, each one only after the user's yes in Basil.

.DESCRIPTION
    Runs as SYSTEM from the scheduled task \Basil\AdminHelper. The task has no trigger: it runs only when Basil
    starts it (schtasks /Run), and the user's account may start it but not change it. Setup
    (scripts\admin\setup-admin-helper.ps1, one UAC prompt the user answers) copies this file to
    C:\Program Files\BasilAdmin\, where only administrators can change it.

    How a request travels:
      1. The user asks Basil for one of the actions below and says yes (the HUD's Confirm, a push "Confirm...", his
         PIN, or an explicit yes in his next message).
      2. Basil writes C:\ProgramData\BasilAdmin\inbox\<id>.json (the user's account can add files there, nothing else)
         and starts the task.
      3. This script reads each request once, deletes it, checks it again against its own list (it trusts
         nothing a request says), does the one named action, and writes results\<id>.json and one line in
         audit.jsonl. Only SYSTEM and Administrators can write those.

    What it never does: run a command, script, program, path, registry value or firewall setting taken from a
    request. A request names an action from the list and picks from fixed choices; anything else is refused and
    logged. Requests older than ten minutes, replays, and more than 30 actions in an hour are refused too.

    Its second job, -Mode console_return, comes from the task \Basil\ConsoleReturn, which Windows starts when a
    session is disconnected (event 24 in TerminalServices-LocalSessionManager/Operational). Basil can't start that
    task, and the user's account can only read it. When the user closes Remote Desktop, his session (Basil and Spotify run in
    it) is left disconnected and the desk screen shows the sign-in screen, so Basil has no mic and no speakers there.
    The event only wakes this script up. It reads the session list itself and waits for things to settle. Only when
    The user's session is disconnected, no other account or connection is around, the console shows the sign-in screen,
    and the session's last disconnect came from a Remote Desktop connection (not the desk itself: switching user,
    or a password sign-in at the lock screen) does it put the session back on the console (tscon) and lock it at
    once (\Basil\LockScreen runs LockWorkStation inside his session). It never moves a session that's in use, at
    the desk or over Remote Desktop.
    Every attempt goes in audit.jsonl, six an hour at most. If it ever can't lock, it disconnects the session again
    and switches itself off until setup runs again. -DryRun reads and judges the sessions and changes nothing.

    Kept to plain ASCII on purpose: Windows PowerShell 5.1 reads a file without a byte-order mark as ANSI.
#>
[CmdletBinding()]
param(
    [ValidateSet('queue', 'console_return')][string]$Mode = 'queue',
    [switch]$DryRun
)
Set-StrictMode -Version 2.0

$script:HelperVersion = '1.1.0'
$script:HelperFile = $PSCommandPath
$script:MaxRequestBytes = 4096
$script:MaxAgeSeconds = 600
$script:MaxFutureSeconds = 60
$script:MaxActionsPerHour = 30
$script:IdPattern = '^[a-f0-9]{32}$'

# The services Basil may restart (never stop, disable or reconfigure). Name -> what the user calls it.
$script:Services = [ordered]@{
    'Audiosrv'             = 'Windows Audio'
    'AudioEndpointBuilder' = 'Windows Audio Endpoint Builder'
    'bthserv'              = 'Bluetooth Support Service'
    'BTAGService'          = 'Bluetooth Audio Gateway Service'
    'Spooler'              = 'Print Spooler'
    'WSearch'              = 'Windows Search'
    'wuauserv'             = 'Windows Update'
    'BITS'                 = 'Background Intelligent Transfer Service'
    'W32Time'              = 'Windows Time'
    'Tailscale'            = 'Tailscale'
}
$script:Minutes = @(0, 1, 2, 3, 5, 10, 15, 20, 25, 30, 45, 60, 90, 120, 180, 240, 300)
$script:PowerSides = @('ac', 'dc', 'both')
$script:LidActions = [ordered]@{ 'nothing' = 0; 'sleep' = 1; 'hibernate' = 2; 'shutdown' = 3 }
$script:OnOff = @('on', 'off')
$script:UpdateModes = @('scan', 'install')

# Every action there is, and the only parameters each one takes.
$script:Actions = [ordered]@{
    'selftest'           = @()
    'restart_audio'      = @()
    'restart_service'    = @('service')
    'sleep_after'        = @('minutes', 'power')
    'screen_off_after'   = @('minutes', 'power')
    'lid_action'         = @('action', 'power')
    'hibernate'          = @('state')
    'windows_update'     = @('mode')
    'defender_update'    = @()
    'bluetooth_reset'    = @()
    'audio_device_reset' = @('device')
    'remote_desktop'     = @('state')
}

$script:TailnetRanges = @('100.64.0.0/10', 'fd7a:115c:a1e0::/48')
$script:RdpRuleGroup = 'Basil'
$script:RdpBuiltinGroup = '@FirewallAPI.dll,-28752'   # Windows' own "Remote Desktop" rules: every network
$script:TsKey = 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server'
$script:RdpTcpKey = 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp'
$script:PowerCfg = Join-Path $env:SystemRoot 'System32\powercfg.exe'

# Back to the desk screen after Remote Desktop (-Mode console_return): how long things settle first, how many
# readings two seconds apart it takes (the user's session must look the same in three in a row), six times an hour at most.
$script:ConsoleReturnSettleSeconds = 4
$script:ConsoleReturnReadings = 30
$script:ConsoleReturnStableReadings = 3
$script:ConsoleReturnPerHour = 6
$script:LockTaskFolder = '\Basil'
$script:LockTaskName = 'LockScreen'
$script:Qwinsta = Join-Path $env:SystemRoot 'System32\qwinsta.exe'
$script:Tscon = Join-Path $env:SystemRoot 'System32\tscon.exe'
$script:TsDiscon = Join-Path $env:SystemRoot 'System32\tsdiscon.exe'

# ------------------------------------------------------------------------------------------------ small helpers
function Get-UnixNow { return [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0 }

function Get-Prop {
    param($Object, [string]$Name)
    if ($null -eq $Object -or $Object -isnot [System.Management.Automation.PSCustomObject]) { return $null }
    $p = $Object.PSObject.Properties[$Name]
    if ($null -eq $p) { return $null }
    return $p.Value
}

function Get-SafeText {
    # a short, harmless label for the audit trail (never used to decide anything)
    param($Value, [int]$Max = 40)
    if ($null -eq $Value) { return '' }
    $t = ([string]$Value) -replace '[^\w .:@/\-]', ''
    if ($t.Length -gt $Max) { $t = $t.Substring(0, $Max) }
    return $t.Trim()
}

function Get-ShortError {
    param($ErrorRecord)
    $m = [string]$ErrorRecord.Exception.Message
    $m = ($m -replace '\s+', ' ').Trim()
    if ($m.Length -gt 300) { $m = $m.Substring(0, 300) }
    return $m
}

function New-Outcome {
    param([bool]$Ok, [string]$Summary, [string[]]$Changed = @(), [hashtable]$Details = @{})
    return @{ ok = $Ok; summary = $Summary; changed = @($Changed); details = $Details }
}

function Join-Dict {
    # a new ordered dictionary with every key of the given ones, later ones winning ([ordered] has no '+')
    $out = [ordered]@{}
    foreach ($d in $args) { if ($null -ne $d) { foreach ($k in @($d.Keys)) { $out[$k] = $d[$k] } } }
    return $out
}

function Get-Choice {
    # the allowed value, in the list's own spelling (never the request's)
    param($Params, [string]$Name, [string[]]$Allowed)
    if ($null -eq $Params) { throw "missing '$Name'" }
    $prop = $Params.PSObject.Properties[$Name]
    if ($null -eq $prop -or $null -eq $prop.Value) { throw "missing '$Name'" }
    $value = [string]$prop.Value
    foreach ($a in $Allowed) { if ($a -ieq $value) { return $a } }
    throw "'$Name' isn't one of the allowed choices"
}

function ConvertTo-CleanParams {
    # A request's action and parameters, checked against the list above. Throws on anything else.
    param([string]$Action, $Params)
    if ([string]::IsNullOrEmpty($Action) -or -not $script:Actions.Contains($Action)) { throw 'unknown action' }
    $allowedNames = @($script:Actions[$Action])
    if ($null -ne $Params) {
        if ($Params -isnot [System.Management.Automation.PSCustomObject]) { throw 'params must be an object' }
        foreach ($p in @($Params.PSObject.Properties)) {
            if ($allowedNames -notcontains $p.Name) { throw "'$($p.Name)' isn't a parameter of $Action" }
        }
    }
    $clean = [ordered]@{}
    switch ($Action) {
        'restart_service' { $clean.service = Get-Choice $Params 'service' @($script:Services.Keys) }
        { $_ -in @('sleep_after', 'screen_off_after') } {
            $clean.minutes = [int](Get-Choice $Params 'minutes' @($script:Minutes | ForEach-Object { [string]$_ }))
            $clean.power = Get-Choice $Params 'power' $script:PowerSides
        }
        'lid_action' {
            $clean.action = Get-Choice $Params 'action' @($script:LidActions.Keys)
            $clean.power = Get-Choice $Params 'power' $script:PowerSides
        }
        { $_ -in @('hibernate', 'remote_desktop') } { $clean.state = Get-Choice $Params 'state' $script:OnOff }
        'windows_update' { $clean.mode = Get-Choice $Params 'mode' $script:UpdateModes }
        'audio_device_reset' {
            $prop = if ($null -ne $Params) { $Params.PSObject.Properties['device'] } else { $null }
            if ($null -eq $prop -or $prop.Value -isnot [string]) { throw "missing 'device'" }
            $d = $prop.Value.Trim()
            # letters, digits, spaces and the punctuation device names use; matched exactly against what's plugged in
            if ($d -notmatch "^[\p{L}\p{N} .,()&+'\u00AE\u2122-]{2,120}$") { throw "'device' isn't a device name" }
            $clean.device = $d
        }
    }
    return $clean
}

function Read-Request {
    # One request file, read once into memory. Returns @{ ok; id; reason } or @{ ok; id; action; params; ... }.
    param([System.IO.FileInfo]$File, [double]$Now)
    $id = [System.IO.Path]::GetFileNameWithoutExtension($File.Name)
    if ($id -cnotmatch $script:IdPattern) { return @{ ok = $false; id = ''; action = ''; reason = 'bad file name' } }
    if ($File.Length -gt $script:MaxRequestBytes) { return @{ ok = $false; id = $id; action = ''; reason = 'too big' } }
    try { $bytes = [System.IO.File]::ReadAllBytes($File.FullName) }
    catch { return @{ ok = $false; id = $id; action = ''; reason = 'unreadable' } }
    if ($bytes.Length -gt $script:MaxRequestBytes) { return @{ ok = $false; id = $id; action = ''; reason = 'too big' } }
    try { $req = [System.Text.Encoding]::UTF8.GetString($bytes) | ConvertFrom-Json -ErrorAction Stop }
    catch { return @{ ok = $false; id = $id; action = ''; reason = 'not JSON' } }
    if ($req -isnot [System.Management.Automation.PSCustomObject]) {
        return @{ ok = $false; id = $id; action = ''; reason = 'not a request' }
    }
    if ([string](Get-Prop $req 'id') -cne $id) {
        return @{ ok = $false; id = $id; action = ''; reason = "the id doesn't match the file name" }
    }
    $action = [string](Get-Prop $req 'action')
    $shownAction = if ($script:Actions.Contains($action)) { $action } else { '?' }
    $at = Get-Prop $req 'requested_at'
    if (-not ($at -is [int] -or $at -is [long] -or $at -is [double] -or $at -is [decimal])) {
        return @{ ok = $false; id = $id; action = $shownAction; reason = 'no request time' }
    }
    $at = [double]$at
    if ($Now - $at -gt $script:MaxAgeSeconds) { return @{ ok = $false; id = $id; action = $shownAction; reason = 'too old' } }
    if ($at - $Now -gt $script:MaxFutureSeconds) {
        return @{ ok = $false; id = $id; action = $shownAction; reason = 'dated in the future' }
    }
    try { $clean = ConvertTo-CleanParams -Action $action -Params (Get-Prop $req 'params') }
    catch { return @{ ok = $false; id = $id; action = $shownAction; reason = (Get-ShortError $_) } }
    return @{
        ok           = $true
        id           = $id
        action       = $action
        params       = $clean
        requested_at = $at
        by           = (Get-SafeText (Get-Prop $req 'by'))
        confirmed    = (Get-SafeText (Get-Prop (Get-Prop $req 'confirmed') 'source') 20)
    }
}

# ------------------------------------------------------------------------------------------------ files and locks
function Enter-Lock {
    param([string]$Name, [int]$Milliseconds = 30000)
    $m = New-Object System.Threading.Mutex($false, $Name)
    $held = $false
    try { $held = $m.WaitOne($Milliseconds) } catch [System.Threading.AbandonedMutexException] { $held = $true }
    return @{ mutex = $m; held = $held }
}

function Exit-Lock {
    param([hashtable]$Lock)
    if ($Lock.held) { try { $Lock.mutex.ReleaseMutex() } catch { } }
    $Lock.mutex.Dispose()
}

function Write-Utf8 {
    param([string]$Path, [string]$Text)
    [System.IO.File]::WriteAllText($Path, $Text, (New-Object System.Text.UTF8Encoding($false)))
}

function Write-Result {
    param([string]$Root, [string]$Id, $Body)
    if ($Id -cnotmatch $script:IdPattern) { return }
    $dir = Join-Path $Root 'results'
    $tmp = Join-Path $dir "$Id.tmp"
    Write-Utf8 $tmp ($Body | ConvertTo-Json -Depth 6 -Compress)
    Move-Item -LiteralPath $tmp -Destination (Join-Path $dir "$Id.json") -Force
}

function Write-Audit {
    param([string]$Root, [System.Collections.IDictionary]$Entry)
    $Entry.ts = Get-UnixNow
    $Entry.helper = $script:HelperVersion
    $line = $Entry | ConvertTo-Json -Depth 5 -Compress
    $path = Join-Path $Root 'audit.jsonl'
    $lock = Enter-Lock 'Global\BasilAdminHelperAudit' 10000
    try {
        if ((Test-Path -LiteralPath $path) -and (Get-Item -LiteralPath $path).Length -gt 1MB) {
            $old = Join-Path $Root ('audit-{0}.jsonl' -f (Get-Date -Format 'yyyyMMddHHmmss'))
            Move-Item -LiteralPath $path -Destination $old -Force
            Get-ChildItem -LiteralPath $Root -Filter 'audit-*.jsonl' -File | Sort-Object Name -Descending |
                Select-Object -Skip 5 | Remove-Item -Force
        }
        [System.IO.File]::AppendAllText($path, $line + "`n", (New-Object System.Text.UTF8Encoding($false)))
    } finally { Exit-Lock $lock }
}

function Update-State {
    # Records a request before it runs. Returns $null when it may run, or why not (a replay, or too many).
    param([string]$Root, [string]$Id, [double]$Now)
    $path = Join-Path $Root 'state.json'
    $lock = Enter-Lock 'Global\BasilAdminHelperState' 10000
    try {
        $seen = @{}
        $runs = @()
        if (Test-Path -LiteralPath $path) {
            try {
                $raw = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
                foreach ($p in (Get-Prop $raw 'seen').PSObject.Properties) { $seen[$p.Name] = [double]$p.Value }
                $runs = @(Get-Prop $raw 'runs' | ForEach-Object { [double]$_ })
            } catch { }
        }
        foreach ($k in @($seen.Keys)) { if ($seen[$k] -lt $Now - 86400) { $seen.Remove($k) } }
        $runs = @($runs | Where-Object { $_ -gt $Now - 3600 })
        if ($seen.ContainsKey($Id)) { return 'already handled (a replay)' }
        if ($runs.Count -ge $script:MaxActionsPerHour) { return 'too many admin actions in the last hour' }
        $seen[$Id] = $Now
        $runs = @($runs) + @($Now)
        Write-Utf8 $path (@{ seen = $seen; runs = $runs } | ConvertTo-Json -Depth 3 -Compress)
        return $null
    } finally { Exit-Lock $lock }
}

# ------------------------------------------------------------------------------------------------ the actions
function Wait-ServiceRunning {
    param([string]$Name, [int]$Seconds = 20)
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        $s = Get-Service -Name $Name -ErrorAction SilentlyContinue
        if ($null -ne $s -and [string]$s.Status -eq 'Running') { return $true }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Restart-AllowedService {
    param([string]$Name)
    $label = $script:Services[$Name]
    $svc = Get-Service -Name $Name -ErrorAction SilentlyContinue
    if ($null -eq $svc) { return (New-Outcome $false "$label isn't installed on this PC.") }
    if ([string]$svc.StartType -eq 'Disabled') {
        return (New-Outcome $false "$label is disabled. I don't change that; you can, in Services.")
    }
    $before = [string]$svc.Status
    $dependents = @($svc.DependentServices | Where-Object { [string]$_.Status -eq 'Running' } | ForEach-Object { $_.Name })
    Restart-Service -Name $Name -Force -ErrorAction Stop -WarningAction SilentlyContinue
    foreach ($d in $dependents) { try { Start-Service -Name $d -ErrorAction Stop -WarningAction SilentlyContinue } catch { } }
    $ok = Wait-ServiceRunning $Name 20
    $after = @(@($Name) + $dependents | ForEach-Object {
            $s = Get-Service -Name $_ -ErrorAction SilentlyContinue
            if ($null -ne $s) { '{0}: {1}' -f $s.DisplayName, $s.Status } })
    $summary = if ($ok) { "Restarted $label; it's running again." } else { "Restarted $label, but it isn't running yet." }
    if ($ok -and $dependents.Count) { $summary = "Restarted $label (and $($dependents -join ', ') with it); it's running again." }
    return (New-Outcome $ok $summary @("restarted $label") @{ before = $before; dependents = $dependents; after = $after })
}

function Restart-AudioStack {
    $r = Restart-AllowedService 'AudioEndpointBuilder'
    $audio = Get-Service -Name 'Audiosrv' -ErrorAction SilentlyContinue
    if ($null -ne $audio -and [string]$audio.Status -ne 'Running') {
        try { Start-Service -Name 'Audiosrv' -ErrorAction Stop } catch { }
    }
    $okAudio = Wait-ServiceRunning 'Audiosrv' 15
    $ok = [bool]$r.ok -and $okAudio
    $summary = if ($ok) { 'Restarted the Windows audio stack (Endpoint Builder and Windows Audio); both are running again.' }
               else { 'Restarted the Windows audio stack, but Windows Audio is not running yet.' }
    return (New-Outcome $ok $summary @('restarted Windows Audio Endpoint Builder', 'restarted Windows Audio') $r.details)
}

function Get-PowerIndex {
    param([string]$Sub, [string]$Setting)
    $lines = @(& $script:PowerCfg /query SCHEME_CURRENT $Sub $Setting 2>$null)
    $ac = $null
    $dc = $null
    foreach ($line in $lines) {
        if ($line -match 'Current AC Power Setting Index:\s*0x([0-9a-fA-F]+)') { $ac = [Convert]::ToInt32($Matches[1], 16) }
        elseif ($line -match 'Current DC Power Setting Index:\s*0x([0-9a-fA-F]+)') { $dc = [Convert]::ToInt32($Matches[1], 16) }
    }
    return @{ ac = $ac; dc = $dc }
}

function Format-Seconds {
    param($Seconds)
    if ($null -eq $Seconds) { return 'unknown' }
    if ([int]$Seconds -eq 0) { return 'never' }
    return ('{0} min' -f [math]::Round([int]$Seconds / 60))
}

function Get-Sides {
    param([string]$Power)
    if ($Power -eq 'both') { return @('ac', 'dc') }
    return @($Power)
}

function Set-PowerTimeout {
    param([string]$Kind, [int]$Minutes, [string]$Power)
    if ($Kind -eq 'standby') { $sub = 'SUB_SLEEP'; $setting = 'STANDBYIDLE'; $label = 'Sleep after' }
    else { $sub = 'SUB_VIDEO'; $setting = 'VIDEOIDLE'; $label = 'Screen off after' }
    $before = Get-PowerIndex $sub $setting
    foreach ($side in (Get-Sides $Power)) {
        & $script:PowerCfg /change ('{0}-timeout-{1}' -f $Kind, $side) $Minutes | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "powercfg refused ($LASTEXITCODE)" }
    }
    $after = Get-PowerIndex $sub $setting
    $parts = @()
    foreach ($side in (Get-Sides $Power)) {
        $name = if ($side -eq 'ac') { 'plugged in' } else { 'on battery' }
        $parts += ('{0} {1} -> {2}' -f $name, (Format-Seconds $before[$side]), (Format-Seconds $after[$side]))
    }
    return (New-Outcome $true ("{0}: {1}." -f $label, ($parts -join '; ')) @("$label set") @{ before = $before; after = $after })
}

function Set-LidAction {
    param([string]$Choice, [string]$Power)
    $value = [int]$script:LidActions[$Choice]
    $before = Get-PowerIndex 'SUB_BUTTONS' 'LIDACTION'
    foreach ($side in (Get-Sides $Power)) {
        $verb = if ($side -eq 'ac') { '/setacvalueindex' } else { '/setdcvalueindex' }
        & $script:PowerCfg $verb SCHEME_CURRENT SUB_BUTTONS LIDACTION $value | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "powercfg refused ($LASTEXITCODE)" }
    }
    & $script:PowerCfg /setactive SCHEME_CURRENT | Out-Null
    $after = Get-PowerIndex 'SUB_BUTTONS' 'LIDACTION'
    $names = @{}
    foreach ($k in $script:LidActions.Keys) { $names[[int]$script:LidActions[$k]] = $k }
    $parts = @()
    foreach ($side in (Get-Sides $Power)) {
        $name = if ($side -eq 'ac') { 'plugged in' } else { 'on battery' }
        $was = if ($null -ne $before[$side] -and $names.ContainsKey([int]$before[$side])) { $names[[int]$before[$side]] } else { 'unknown' }
        $now = if ($null -ne $after[$side] -and $names.ContainsKey([int]$after[$side])) { $names[[int]$after[$side]] } else { 'unknown' }
        $parts += ('{0} {1} -> {2}' -f $name, $was, $now)
    }
    return (New-Outcome $true ('Closing the lid: {0}.' -f ($parts -join '; ')) @('lid action set') @{ before = $before; after = $after })
}

function Set-Hibernate {
    param([string]$State)
    $key = 'HKLM:\SYSTEM\CurrentControlSet\Control\Power'
    $before = (Get-ItemProperty -LiteralPath $key -ErrorAction SilentlyContinue).HibernateEnabled
    & $script:PowerCfg /hibernate $State | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "powercfg refused ($LASTEXITCODE)" }
    $after = (Get-ItemProperty -LiteralPath $key -ErrorAction SilentlyContinue).HibernateEnabled
    $word = if ($State -eq 'on') { 'on' } else { 'off' }
    return (New-Outcome $true "Hibernate is $word." @("hibernate $word") @{ before = $before; after = $after })
}

function Send-Progress {
    param([hashtable]$Ctx, [string]$Text)
    if ($null -eq $Ctx -or -not $Ctx.Root) { return }
    $body = Join-Dict $Ctx.Base ([ordered]@{ status = 'running'; summary = $Text; started = $Ctx.Started; helper = $script:HelperVersion })
    try { Write-Result -Root $Ctx.Root -Id $Ctx.Id -Body $body } catch { }
}

function Invoke-WindowsUpdate {
    param([string]$Mode, [hashtable]$Ctx)
    $lock = Enter-Lock 'Global\BasilAdminWindowsUpdate' 0
    if (-not $lock.held) {
        Exit-Lock $lock
        return (New-Outcome $false 'Windows Update is already running from an earlier request.')
    }
    try {
        $session = New-Object -ComObject 'Microsoft.Update.Session'
        $session.ClientApplicationID = 'Basil admin helper'
        Send-Progress $Ctx 'Checking Windows Update...'
        $found = $session.CreateUpdateSearcher().Search("IsInstalled=0 and IsHidden=0 and Type='Software'")
        $all = @()
        foreach ($u in $found.Updates) { $all += $u }
        $needed = @($all | Where-Object { -not $_.BrowseOnly })
        $optional = @($all | Where-Object { $_.BrowseOnly })
        if ($Mode -eq 'scan') {
            $titles = @($needed | ForEach-Object { $_.Title })
            $mb = [math]::Round((($needed | Measure-Object -Property MaxDownloadSize -Sum).Sum) / 1MB)
            $summary = if ($needed.Count -eq 0) { 'Windows is up to date.' }
                       else { '{0} update(s) waiting (about {1} MB): {2}.' -f $needed.Count, $mb, (($titles | Select-Object -First 4) -join '; ') }
            if ($optional.Count) { $summary += (' {0} optional one(s) not counted.' -f $optional.Count) }
            return (New-Outcome $true $summary @() @{ waiting = $titles; optional = @($optional | ForEach-Object { $_.Title }) })
        }
        $coll = New-Object -ComObject 'Microsoft.Update.UpdateColl'
        $skipped = @()
        foreach ($u in $needed) {
            if (-not $u.EulaAccepted) { $skipped += ('{0} (its license needs your OK in Settings)' -f $u.Title); continue }
            if ($u.InstallationBehavior.CanRequestUserInput) { $skipped += ('{0} (it asks questions while installing)' -f $u.Title); continue }
            [void]$coll.Add($u)
        }
        if ($coll.Count -eq 0) {
            $summary = if ($skipped.Count) { 'Nothing I can install on my own: ' + ($skipped -join '; ') + '.' } else { 'Windows is up to date.' }
            return (New-Outcome $true $summary @() @{ skipped = $skipped })
        }
        Send-Progress $Ctx ('Downloading {0} update(s)...' -f $coll.Count)
        $downloader = $session.CreateUpdateDownloader()
        $downloader.Updates = $coll
        [void]$downloader.Download()
        $ready = New-Object -ComObject 'Microsoft.Update.UpdateColl'
        foreach ($u in $coll) { if ($u.IsDownloaded) { [void]$ready.Add($u) } }
        if ($ready.Count -eq 0) { return (New-Outcome $false "The updates didn't download; Windows Update may be busy. Try again later.") }
        Send-Progress $Ctx ('Installing {0} update(s)...' -f $ready.Count)
        $installer = $session.CreateUpdateInstaller()
        $installer.Updates = $ready
        $result = $installer.Install()
        $installed = @()
        $failed = @()
        for ($i = 0; $i -lt $ready.Count; $i++) {
            $code = [int]$result.GetUpdateResult($i).ResultCode
            if ($code -eq 2 -or $code -eq 3) { $installed += $ready.Item($i).Title } else { $failed += $ready.Item($i).Title }
        }
        $reboot = [bool]$result.RebootRequired
        $summary = 'Installed {0} update(s)' -f $installed.Count
        if ($failed.Count) { $summary += ('; {0} failed ({1})' -f $failed.Count, ($failed -join '; ')) }
        $summary += '.'
        if ($reboot) { $summary += ' A restart finishes them; I did not restart.' }
        if ($skipped.Count) { $summary += (' Left for you: ' + ($skipped -join '; ') + '.') }
        return (New-Outcome ($failed.Count -eq 0) $summary @($installed | ForEach-Object { "installed $_" }) @{ installed = $installed; failed = $failed; reboot_required = $reboot; skipped = $skipped })
    } finally { Exit-Lock $lock }
}

function Update-Defender {
    $before = Get-MpComputerStatus -ErrorAction Stop
    Update-MpSignature -ErrorAction Stop
    $after = Get-MpComputerStatus -ErrorAction Stop
    $summary = 'Defender definitions updated: {0} -> {1} ({2} days old now).' -f $before.AntivirusSignatureVersion, $after.AntivirusSignatureVersion, $after.AntivirusSignatureAge
    if ($before.AntivirusSignatureVersion -eq $after.AntivirusSignatureVersion) {
        $summary = 'Defender definitions were already current ({0}).' -f $after.AntivirusSignatureVersion
    }
    return (New-Outcome $true $summary @('Defender definitions') @{ before = [string]$before.AntivirusSignatureVersion; after = [string]$after.AntivirusSignatureVersion })
}

function Reset-PnpDeviceSafely {
    # off, a pause, back on (three tries), then wait until Windows says it's working
    param([string]$InstanceId, [int]$PauseSeconds = 3)
    Disable-PnpDevice -InstanceId $InstanceId -Confirm:$false -ErrorAction Stop
    Start-Sleep -Seconds $PauseSeconds
    $enabled = $false
    for ($try = 1; $try -le 3 -and -not $enabled; $try++) {
        try { Enable-PnpDevice -InstanceId $InstanceId -Confirm:$false -ErrorAction Stop; $enabled = $true }
        catch { Start-Sleep -Seconds 2 }
    }
    if (-not $enabled) { return $false }
    $deadline = (Get-Date).AddSeconds(15)
    while ((Get-Date) -lt $deadline) {
        $d = Get-PnpDevice -InstanceId $InstanceId -ErrorAction SilentlyContinue
        if ($null -ne $d -and [string]$d.Status -eq 'OK') { return $true }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Reset-BluetoothAdapter {
    # the radio itself (USB/PCI), never the paired devices under it
    $radios = @(Get-PnpDevice -Class Bluetooth -PresentOnly -ErrorAction Stop |
            Where-Object { [string]$_.InstanceId -match '^(USB|PCI|ACPI|SDIO|UART)\\' })
    if ($radios.Count -eq 0) { return (New-Outcome $false 'No Bluetooth adapter is present.') }
    $names = @($radios | ForEach-Object { $_.FriendlyName })
    $bad = @()
    foreach ($r in $radios) { if (-not (Reset-PnpDeviceSafely $r.InstanceId 3)) { $bad += $r.FriendlyName } }
    if ($bad.Count) {
        return (New-Outcome $false ('Reset {0}, but {1} did not come back. Device Manager, Bluetooth, Enable device brings it back.' -f ($names -join ', '), ($bad -join ', ')) @('Bluetooth adapter reset') @{ adapters = $names })
    }
    return (New-Outcome $true ('Reset the Bluetooth adapter ({0}); it is back on. Paired speakers and phones reconnect on their own in a few seconds.' -f ($names -join ', ')) @('Bluetooth adapter reset') @{ adapters = $names })
}

function Reset-SoundDevice {
    param([string]$Device)
    $found = @(Get-PnpDevice -Class MEDIA -PresentOnly -ErrorAction Stop | Where-Object { [string]$_.FriendlyName -ieq $Device })
    if ($found.Count -eq 0) { return (New-Outcome $false "No sound device called '$Device' is connected.") }
    if ($found.Count -gt 1) { return (New-Outcome $false "More than one device is called '$Device'; I won't guess which.") }
    $name = $found[0].FriendlyName
    if (-not (Reset-PnpDeviceSafely $found[0].InstanceId 2)) {
        return (New-Outcome $false "Reset $name, but it did not come back. Unplugging it and plugging it in again brings it back." @("reset $name"))
    }
    return (New-Outcome $true "Reset $name; Windows says it's working again." @("reset $name"))
}

function Set-RdpTailnetRules {
    param([int]$Port, [bool]$Enabled)
    $state = if ($Enabled) { 'True' } else { 'False' }
    foreach ($proto in @('TCP', 'UDP')) {
        $name = "Basil-RDP-Tailscale-$proto"
        Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction SilentlyContinue
        New-NetFirewallRule -Name $name -DisplayName "Basil: Remote Desktop over Tailscale ($proto-In)" -Group $script:RdpRuleGroup `
            -Description "Remote Desktop from the user's own tailnet devices only: tailnet addresses, on the Tailscale adapter. Made by Basil's admin helper." `
            -Direction Inbound -Action Allow -Protocol $proto -LocalPort $Port -RemoteAddress $script:TailnetRanges `
            -InterfaceAlias 'Tailscale' -Profile Any -Program '%SystemRoot%\system32\svchost.exe' -Service 'TermService' `
            -EdgeTraversalPolicy Block -Enabled $state -ErrorAction Stop | Out-Null
    }
}

function Set-RemoteDesktop {
    param([string]$State)
    $before = [int](Get-ItemProperty -LiteralPath $script:TsKey).fDenyTSConnections
    if ($State -eq 'off') {
        Set-ItemProperty -LiteralPath $script:TsKey -Name 'fDenyTSConnections' -Value 1 -Type DWord
        foreach ($proto in @('TCP', 'UDP')) {
            Get-NetFirewallRule -Name "Basil-RDP-Tailscale-$proto" -ErrorAction SilentlyContinue |
                Disable-NetFirewallRule -ErrorAction SilentlyContinue
        }
        $summary = if ($before -eq 1) { 'Remote Desktop was already off.' } else { 'Remote Desktop is off. The Tailscale-only rule stays, switched off, for next time.' }
        return (New-Outcome $true $summary @('Remote Desktop off') @{ was_on = ($before -eq 0) })
    }
    $adapter = Get-NetAdapter -Name 'Tailscale' -ErrorAction SilentlyContinue
    if ($null -eq $adapter) {
        return (New-Outcome $false "Tailscale's network adapter isn't on this PC, so I won't turn Remote Desktop on: it would have no safe way in.")
    }
    $port = [int](Get-ItemProperty -LiteralPath $script:RdpTcpKey).PortNumber
    if ($port -le 0) { $port = 3389 }
    Set-RdpTailnetRules -Port $port -Enabled $true
    # Windows' own Remote Desktop rules let in every network; they stay off
    $builtin = @(Get-NetFirewallRule -Group $script:RdpBuiltinGroup -ErrorAction SilentlyContinue | Where-Object { [string]$_.Enabled -eq 'True' })
    if ($builtin.Count) { $builtin | Disable-NetFirewallRule -ErrorAction Stop }
    Set-ItemProperty -LiteralPath $script:RdpTcpKey -Name 'UserAuthentication' -Value 1 -Type DWord   # NLA
    Set-ItemProperty -LiteralPath $script:RdpTcpKey -Name 'SecurityLayer' -Value 2 -Type DWord        # TLS
    Set-ItemProperty -LiteralPath $script:TsKey -Name 'fDenyTSConnections' -Value 0 -Type DWord
    $svc = Get-Service -Name 'TermService' -ErrorAction SilentlyContinue
    if ($null -ne $svc -and [string]$svc.Status -ne 'Running') { Start-Service -Name 'TermService' -ErrorAction Stop }
    $listening = $false
    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline -and -not $listening) {
        $listening = $null -ne (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
        if (-not $listening) { Start-Sleep -Milliseconds 500 }
    }
    $ip = @(Get-NetIPAddress -InterfaceAlias 'Tailscale' -AddressFamily IPv4 -ErrorAction SilentlyContinue | ForEach-Object { $_.IPAddress }) | Select-Object -First 1
    $where = if ($ip) { "$env:COMPUTERNAME ($ip)" } else { $env:COMPUTERNAME }
    $summary = "Remote Desktop is on for your tailnet only: connect to $where with your Microsoft account. Network Level Authentication is required, and Windows' own rules that would open it to every network are off."
    if ($builtin.Count) { $summary += (' Switched off {0} of those rules.' -f $builtin.Count) }
    if (-not $listening) { $summary += ' It is not listening yet; give it a minute.' }
    return (New-Outcome $listening $summary @('Remote Desktop on (tailnet only)') @{ port = $port; tailnet_ip = $ip; builtin_rules_turned_off = $builtin.Count; was_on = ($before -eq 0) })
}

function Get-WritersOtherThanAdmins {
    # who besides SYSTEM, Administrators and TrustedInstaller could change this file or folder
    param([string]$Path)
    $trusted = @('S-1-5-18', 'S-1-5-32-544', 'S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464')
    $acl = Get-Acl -LiteralPath $Path
    $out = @()
    $owner = $acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value
    if ($trusted -notcontains $owner) { $out += "owner $owner" }
    foreach ($ace in $acl.Access) {
        if ([string]$ace.AccessControlType -ne 'Allow') { continue }
        $sid = $ace.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value
        if ($trusted -contains $sid) { continue }
        if (([int64]$ace.FileSystemRights -band 0x500D0156) -ne 0) { $out += $sid }
    }
    return $out
}

function Invoke-SelfTest {
    param([string]$Root = '')
    $me = [System.Security.Principal.WindowsIdentity]::GetCurrent()
    $admin = (New-Object System.Security.Principal.WindowsPrincipal($me)).IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)
    $hash = ''
    $writers = @()
    if ($script:HelperFile -and (Test-Path -LiteralPath $script:HelperFile)) {
        $hash = (Get-FileHash -LiteralPath $script:HelperFile -Algorithm SHA256).Hash.ToLower()
        $writers = @(Get-WritersOtherThanAdmins $script:HelperFile) + @(Get-WritersOtherThanAdmins (Split-Path -Parent $script:HelperFile))
    }
    $ok = $admin -and $writers.Count -eq 0
    $summary = "The admin helper answered as $($me.Name) (version $script:HelperVersion)."
    if ($writers.Count) { $summary += ' Warning: someone other than administrators could change it: ' + ($writers -join ', ') }
    $back = if ($Root) { Get-ConsoleReturnReadiness $Root } else { $null }
    if ($null -ne $back) {
        $ready = $back.lock_task -and $back.event_task -and -not $back.off -and $back.verdict -ne 'none'
        if ($ready) { $summary += " Back to the desk screen after Remote Desktop: ready (right now $($back.why), so nothing to do)." }
        else {
            $why = @()
            if (-not $back.event_task) { $why += 'its task \Basil\ConsoleReturn is missing' }
            if (-not $back.lock_task) { $why += 'the lock task \Basil\LockScreen is missing' }
            if ($back.off) { $why += "it switched itself off ($($back.off))" }
            if ($back.verdict -eq 'none') { $why += $back.why }
            $summary += ' Back to the desk screen after Remote Desktop: NOT ready: ' + ($why -join '; ') + '.'
            $ok = $false
        }
    }
    return (New-Outcome $ok $summary @() @{ user = $me.Name; system = $me.IsSystem; admin = $admin; version = $script:HelperVersion; sha256 = $hash; actions = @($script:Actions.Keys); writers = $writers; console_return = $back })
}

function Invoke-AdminAction {
    param([string]$Action, $Params, [hashtable]$Ctx)
    switch ($Action) {
        'selftest' { return (Invoke-SelfTest -Root $Ctx.Root) }
        'restart_audio' { return (Restart-AudioStack) }
        'restart_service' { return (Restart-AllowedService -Name $Params.service) }
        'sleep_after' { return (Set-PowerTimeout -Kind 'standby' -Minutes $Params.minutes -Power $Params.power) }
        'screen_off_after' { return (Set-PowerTimeout -Kind 'monitor' -Minutes $Params.minutes -Power $Params.power) }
        'lid_action' { return (Set-LidAction -Choice $Params.action -Power $Params.power) }
        'hibernate' { return (Set-Hibernate -State $Params.state) }
        'windows_update' { return (Invoke-WindowsUpdate -Mode $Params.mode -Ctx $Ctx) }
        'defender_update' { return (Update-Defender) }
        'bluetooth_reset' { return (Reset-BluetoothAdapter) }
        'audio_device_reset' { return (Reset-SoundDevice -Device $Params.device) }
        'remote_desktop' { return (Set-RemoteDesktop -State $Params.state) }
    }
    throw 'unknown action'
}

# ------------------------------------------------------------------------------------------------ one request
function Invoke-Request {
    param([string]$Root, [hashtable]$R)
    $base = [ordered]@{
        id = $R.id; action = $R.action; params = $(if ($R.ContainsKey('params')) { $R.params } else { @{} })
        origin = 'inbox'; by = $(if ($R.ContainsKey('by')) { $R.by } else { '' })
        confirmed = $(if ($R.ContainsKey('confirmed')) { $R.confirmed } else { '' })
    }
    $resultFile = if ($R.id) { Join-Path (Join-Path $Root 'results') "$($R.id).json" } else { '' }
    if (-not $R.ok) {
        Write-Audit $Root (Join-Dict $base @{ status = 'refused'; summary = $R.reason })
        if ($resultFile -and -not (Test-Path -LiteralPath $resultFile)) {
            Write-Result $Root $R.id (Join-Dict $base ([ordered]@{ status = 'refused'; summary = "Refused: $($R.reason)."; helper = $script:HelperVersion }))
        }
        return
    }
    $why = Update-State -Root $Root -Id $R.id -Now (Get-UnixNow)
    if ($why) {
        Write-Audit $Root (Join-Dict $base @{ status = 'refused'; summary = $why })
        if (-not (Test-Path -LiteralPath $resultFile)) {
            Write-Result $Root $R.id (Join-Dict $base ([ordered]@{ status = 'refused'; summary = "Refused: $why."; helper = $script:HelperVersion }))
        }
        return
    }
    $started = Get-UnixNow
    $ctx = @{ Root = $Root; Id = $R.id; Base = $base; Started = $started }
    Send-Progress $ctx 'Working on it.'
    Write-Audit $Root (Join-Dict $base @{ status = 'started'; summary = '' })
    try {
        $raw = Invoke-AdminAction -Action $R.action -Params $R.params -Ctx $ctx
        $out = @($raw) | Where-Object { $_ -is [hashtable] -and $_.ContainsKey('ok') } | Select-Object -Last 1
        if ($null -eq $out) { $out = New-Outcome $false 'The action finished without saying how it went.' }
    } catch {
        $out = New-Outcome $false ('It failed: ' + (Get-ShortError $_))
    }
    $status = if ($out.ok) { 'done' } else { 'failed' }
    $body = Join-Dict $base ([ordered]@{
            status = $status; summary = $out.summary; changed = @($out.changed); details = $out.details
            started = $started; finished = (Get-UnixNow); helper = $script:HelperVersion
        })
    Write-Result $Root $R.id $body
    Write-Audit $Root (Join-Dict $base @{ status = $status; summary = $out.summary; changed = @($out.changed) })
}

# ------------------------------------------------------------------------------------------------ back to the desk screen
# -Mode console_return, from \Basil\ConsoleReturn (see the top of this file). Every call into Windows is one small
# function, so the tests can swap in canned session tables and never touch a real session.
function Read-SessionLines {
    # qwinsta's table of sessions (read-only)
    $ErrorActionPreference = 'Continue'
    $out = @(& $script:Qwinsta 2>$null)
    if ($LASTEXITCODE -ne 0) { return @() }
    return $out
}

function ConvertFrom-SessionTable {
    # qwinsta's table -> one @{ name; user; id; state } per session, or $null when it can't be read for sure. The
    # columns come from the header, so a disconnected session's empty name doesn't shift the rest.
    param([string[]]$Lines)
    $all = @($Lines | ForEach-Object { [string]$_ })
    $at = -1
    for ($i = 0; $i -lt $all.Count; $i++) {
        if ($all[$i] -cmatch '^.SESSIONNAME +USERNAME +ID +STATE') { $at = $i; break }
    }
    if ($at -lt 0) { return $null }
    $header = $all[$at]
    $cUser = $header.IndexOf('USERNAME')
    $cIdEnd = $header.IndexOf(' ID ') + 3
    $cState = $header.IndexOf('STATE')
    if ($cUser -lt 2 -or $cIdEnd -le $cUser -or $cState -le $cIdEnd) { return $null }
    $rows = @()
    for ($i = $at + 1; $i -lt $all.Count; $i++) {
        $line = $all[$i]
        if ($line.Trim() -eq '') { continue }
        if ($line.Length -le $cState) { return $null }
        if ($line.Substring($cUser, $cIdEnd - $cUser) -notmatch '^(?<user>.*?) *(?<id>\d{1,9})$') { return $null }
        $user = $Matches['user'].Trim()
        $id = [int]$Matches['id']
        $state = @($line.Substring($cState).Trim() -split ' +')[0]
        if ($state -cnotmatch '^[A-Za-z]+$') { return $null }
        $rows += , @{ name = $line.Substring(1, $cUser - 1).Trim(); user = $user; id = $id; state = $state }
    }
    return , $rows
}

function Get-ConsoleReturnPlan {
    # One reading of the session table, judged. Returns @{ verdict; id; why }:
    #   reattach  the user's session is disconnected, no other account or connection is around, and the console shows
    #             the sign-in screen: it may go back onto the console (and is locked there)
    #   active    the user's session is in use, at the desk or over Remote Desktop: nothing to do
    #   wait      something is still changing (a Remote Desktop connection being made, another account): look again
    #   none      nothing this may touch (no session of his, more than one, or a table it can't read)
    param($Rows, [string]$User)
    if ($null -eq $Rows) { return @{ verdict = 'none'; id = -1; why = "the session list couldn't be read" } }
    if (-not $User) { return @{ verdict = 'none'; id = -1; why = 'no account is set up for this' } }
    $mine = @($Rows | Where-Object { $_.user -ieq $User })
    if ($mine.Count -eq 0) { return @{ verdict = 'none'; id = -1; why = "you aren't signed in" } }
    if ($mine.Count -gt 1) { return @{ verdict = 'none'; id = -1; why = 'you have more than one session' } }
    $me = $mine[0]
    if ($me.state -eq 'Active') {
        $where = if ($me.name -eq 'console') { 'at the desk' } elseif ($me.name -like 'rdp-tcp#*') { 'over Remote Desktop' } else { "in $($me.name)" }
        return @{ verdict = 'active'; id = $me.id; why = "your session is in use $where" }
    }
    if ($me.state -ne 'Disc') { return @{ verdict = 'wait'; id = $me.id; why = "your session is $($me.state)" } }
    $console = $false
    foreach ($r in @($Rows)) {
        if ($r.id -eq $me.id -or $r.id -eq 0 -or $r.state -eq 'Listen') { continue }
        if ($r.user) { return @{ verdict = 'wait'; id = $me.id; why = 'another account is signed in' } }
        if ($r.name -eq 'console' -and $r.state -eq 'Conn') { $console = $true; continue }
        return @{ verdict = 'wait'; id = $me.id; why = "a connection is being made ($($r.name) $($r.state))" }
    }
    if (-not $console) { return @{ verdict = 'wait'; id = $me.id; why = "the desk screen isn't at the sign-in screen yet" } }
    return @{ verdict = 'reattach'; id = $me.id; why = 'your session is disconnected and the desk screen shows the sign-in screen' }
}

function Get-ConsoleReturnUser {
    # whose session this may move: the account setup recorded in installed.json (only administrators write it)
    param([string]$Root)
    try {
        $info = Get-Content -LiteralPath (Join-Path $Root 'installed.json') -Raw -ErrorAction Stop | ConvertFrom-Json
        $user = [string](Get-Prop (Get-Prop $info 'console_return') 'user')
        if ($user -cmatch '^[A-Za-z0-9._ -]{1,20}$') { return $user }
    } catch { }
    return ''
}

function ConvertFrom-DisconnectEvent {
    # one "session has been disconnected" entry (event 24) -> @{ session; user; address }, or $null
    param([string]$Xml)
    try {
        $data = ([xml]$Xml).Event.UserData.EventXML
        return @{ session = [string]$data.SessionID; user = @(([string]$data.User) -split '\\')[-1]; address = [string]$data.Address }
    } catch { return $null }
}

function Get-LastDisconnect {
    # Where the user's session was last disconnected from, by the newest entry for it in the session manager's log:
    # 'remote' (a Remote Desktop connection's address), 'desk' (LOCAL: switching user, or a password sign-in at the
    # lock screen, with someone right there), or '' when the log doesn't say. It can only hold this back, never
    # make it act: the session table decides that.
    param([int]$Id, [string]$User)
    try {
        $events = @(Get-WinEvent -LogName 'Microsoft-Windows-TerminalServices-LocalSessionManager/Operational' `
                -FilterXPath '*[System[EventID=24]]' -MaxEvents 20 -ErrorAction Stop)
    } catch { return '' }
    foreach ($e in $events) {   # newest first
        $d = ConvertFrom-DisconnectEvent ($e.ToXml())
        if ($null -eq $d -or $d.session -ne [string]$Id -or $d.user -ine $User) { continue }
        if ($d.address -eq 'LOCAL') { return 'desk' }
        if ($d.address) { return 'remote' }
        return ''
    }
    return ''
}

function Test-SessionLocked {
    # the lock (or sign-in) screen is up in that session: Windows runs LogonUI there only then
    param([int]$Id)
    return (@(Get-Process -Name 'LogonUI' -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $Id }).Count -gt 0)
}

function Get-LockTask {
    # \Basil\LockScreen: setup registers it to run "rundll32 user32.dll,LockWorkStation" as the user, inside his own
    # session (LockWorkStation only locks the session it runs in). $null when it isn't there.
    try {
        $svc = New-Object -ComObject 'Schedule.Service'
        $svc.Connect()
        return $svc.GetFolder($script:LockTaskFolder).GetTask($script:LockTaskName)
    } catch { return $null }
}

function Start-LockTask {
    param($Task, [int]$Id)
    if ($null -eq $Task) { return $false }
    try { [void]$Task.RunEx($null, 4, $Id, ''); return $true }   # 4: in that session
    catch { try { [void]$Task.Run($null); return $true } catch { return $false } }
}

function Invoke-Tscon {
    # The user's session onto the physical console (SYSTEM needs no password for it; nothing else changes)
    param([int]$Id)
    $ErrorActionPreference = 'Continue'
    $said = @(& $script:Tscon $Id '/dest:console' 2>&1 | ForEach-Object { [string]$_ })
    return @{ ok = ($LASTEXITCODE -eq 0); said = (($said -join ' ') -replace '\s+', ' ').Trim() }
}

function Invoke-TsDiscon {
    # the way back when it can't be locked: disconnected again, and the sign-in screen on the desk
    param([int]$Id)
    $ErrorActionPreference = 'Continue'
    $said = @(& $script:TsDiscon $Id 2>&1 | ForEach-Object { [string]$_ })
    return @{ ok = ($LASTEXITCODE -eq 0); said = (($said -join ' ') -replace '\s+', ' ').Trim() }
}

function Wait-Seconds {
    param([double]$Seconds)
    Start-Sleep -Milliseconds ([int]($Seconds * 1000))
}

function Read-ConsoleReturnState {
    # console-return.json: when it acted in the last hour, whether it switched itself off, and the last outcome
    param([string]$Root)
    $state = @{ runs = @(); disabled = ''; capped = 0.0 }
    $path = Join-Path $Root 'console-return.json'
    if (Test-Path -LiteralPath $path) {
        try {
            $raw = Get-Content -LiteralPath $path -Raw -ErrorAction Stop | ConvertFrom-Json
            $state.runs = @(@(Get-Prop $raw 'runs') | Where-Object { $null -ne $_ } | ForEach-Object { [double]$_ })
            $state.disabled = [string](Get-Prop $raw 'disabled')
            $capped = Get-Prop $raw 'capped'
            if ($null -ne $capped) { $state.capped = [double]$capped }
        } catch { }
    }
    return $state
}

function Save-ConsoleReturnState {
    param([string]$Root, [hashtable]$State, [string]$Verdict, [string]$Why)
    $body = [ordered]@{
        runs = @($State.runs); disabled = $State.disabled; capped = $State.capped
        last = [ordered]@{ ts = (Get-UnixNow); verdict = $Verdict; why = $Why }
    }
    $path = Join-Path $Root 'console-return.json'
    Write-Utf8 "$path.tmp" ($body | ConvertTo-Json -Depth 4 -Compress)
    Move-Item -LiteralPath "$path.tmp" -Destination $path -Force
}

function Write-ConsoleReturnAudit {
    param([string]$Root, [string]$Status, [string]$Summary, [hashtable]$Details = @{})
    Write-Audit $Root ([ordered]@{
            id = [guid]::NewGuid().ToString('N'); action = 'console_return'; params = @{}; origin = 'event'
            by = 'windows'; confirmed = ''; status = $Status; summary = $Summary; details = $Details })
}

function Get-ConsoleReturnReadiness {
    # for the self-test: set up, both tasks there, not switched off, and how the sessions look right now
    param([string]$Root)
    $user = Get-ConsoleReturnUser $Root
    if (-not $user) { return $null }
    $plan = Get-ConsoleReturnPlan (ConvertFrom-SessionTable (Read-SessionLines)) $user
    $eventTask = $false
    try {
        $svc = New-Object -ComObject 'Schedule.Service'
        $svc.Connect()
        [void]$svc.GetFolder($script:LockTaskFolder).GetTask('ConsoleReturn')
        $eventTask = $true
    } catch { }
    $state = Read-ConsoleReturnState $Root
    return [ordered]@{ user = $user; verdict = $plan.verdict; why = $plan.why; lock_task = ($null -ne (Get-LockTask))
                       event_task = $eventTask; off = $state.disabled }
}

function Invoke-Reattach {
    # The user's disconnected session back onto the console, locked. Returns @{ status; summary; details; switch_off }.
    param([int]$Id, [string]$User)
    $task = Get-LockTask
    if ($null -eq $task) {
        return @{ status = 'failed'; summary = 'The lock task (\Basil\LockScreen) is missing, so your session stays disconnected. Running the setup again puts it back.'
                  details = @{ session = $Id }; switch_off = $false }
    }
    # A look before anything happens, and another right before it moves: still disconnected, nobody else around.
    $plan = Get-ConsoleReturnPlan (ConvertFrom-SessionTable (Read-SessionLines)) $User
    if ($plan.verdict -ne 'reattach' -or $plan.id -ne $Id) {
        return @{ status = 'skipped'; summary = "Left your session alone: $($plan.why)."; details = @{ session = $Id }; switch_off = $false }
    }
    # Lock it where it is first, so it reaches the desk screen already locked. Windows may not lock a disconnected
    # session; then it's locked the moment it arrives.
    $lockedFirst = Test-SessionLocked $Id
    if (-not $lockedFirst) {
        [void](Start-LockTask $task $Id)
        for ($i = 0; $i -lt 6 -and -not $lockedFirst; $i++) { Wait-Seconds 0.25; $lockedFirst = Test-SessionLocked $Id }
    }
    $plan = Get-ConsoleReturnPlan (ConvertFrom-SessionTable (Read-SessionLines)) $User
    if ($plan.verdict -ne 'reattach' -or $plan.id -ne $Id) {
        return @{ status = 'skipped'; summary = "Left your session alone: $($plan.why)."; details = @{ session = $Id }; switch_off = $false }
    }
    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    $moved = Invoke-Tscon $Id
    if (-not $moved.ok) {
        return @{ status = 'failed'; summary = "Windows wouldn't put your session back on the desk screen ($($moved.said)); it stays disconnected."
                  details = @{ session = $Id }; switch_off = $false }
    }
    $locked = Test-SessionLocked $Id
    for ($try = 1; $try -le 2 -and -not $locked; $try++) {
        [void](Start-LockTask $task $Id)
        for ($i = 0; $i -lt 20 -and -not $locked; $i++) { Wait-Seconds 0.25; $locked = Test-SessionLocked $Id }
    }
    $seconds = [math]::Round($clock.ElapsedMilliseconds / 1000.0, 2)
    $details = @{ session = $Id; locked_before = [bool]$lockedFirst; seconds_to_lock = $seconds }
    if ($locked) {
        $how = if ($lockedFirst) { 'it was already locked when it got there' } else { "locked $seconds s after it got there" }
        return @{ status = 'done'; summary = "Put your session back on the desk screen after Remote Desktop and locked it ($how)."
                  details = $details; switch_off = $false }
    }
    $back = Invoke-TsDiscon $Id
    $details.disconnected_again = [bool]$back.ok
    $how = if ($back.ok) { 'so I disconnected it again' } else { "and disconnecting it again failed too ($($back.said))" }
    return @{ status = 'failed'; summary = "Put your session back on the desk screen but couldn't lock it, $how. This is switched off until the setup runs again."
              details = $details; switch_off = $true }
}

function Invoke-ConsoleReturn {
    # Windows' "session disconnected" event started this. The event only wakes it: it judges the real sessions.
    param([string]$Root = (Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'BasilAdmin'), [switch]$DryRun)
    $ErrorActionPreference = 'Stop'
    $env:PSModulePath = Join-Path $PSHOME 'Modules'   # Windows' own modules only, never one from a user's folder
    $user = Get-ConsoleReturnUser $Root
    if ($DryRun) {
        $plan = Get-ConsoleReturnPlan (ConvertFrom-SessionTable (Read-SessionLines)) $user
        $locked = $false
        $from = ''
        if ($plan.id -ge 0) { $locked = Test-SessionLocked $plan.id; $from = Get-LastDisconnect -Id $plan.id -User $user }
        return [ordered]@{ dry_run = $true; user = $user; verdict = $plan.verdict; session = $plan.id; why = $plan.why
                           locked = $locked; last_disconnect = $from }
    }
    if (-not $user) { return }
    $lock = Enter-Lock 'Global\BasilAdminConsoleReturn' 0
    if (-not $lock.held) { Exit-Lock $lock; return }   # an earlier run is still watching
    try {
        $state = Read-ConsoleReturnState $Root
        if ($state.disabled) { Save-ConsoleReturnState $Root $state 'off' $state.disabled; return }
        Wait-Seconds $script:ConsoleReturnSettleSeconds
        $plan = $null
        $same = 0
        $lastId = -1
        for ($i = 0; $i -lt $script:ConsoleReturnReadings; $i++) {
            if ($i) { Wait-Seconds 2 }
            $plan = Get-ConsoleReturnPlan (ConvertFrom-SessionTable (Read-SessionLines)) $user
            if ($plan.verdict -eq 'active' -or $plan.verdict -eq 'none') { break }
            if ($plan.verdict -ne 'reattach') { $same = 0; continue }
            if ($plan.id -eq $lastId) { $same++ } else { $same = 1; $lastId = $plan.id }
            if ($same -ge $script:ConsoleReturnStableReadings) { break }
        }
        if ($plan.verdict -ne 'reattach' -or $same -lt $script:ConsoleReturnStableReadings) {
            Save-ConsoleReturnState $Root $state $plan.verdict $plan.why
            return
        }
        $from = Get-LastDisconnect -Id $plan.id -User $user
        if ($from -ne 'remote') {
            $why = if ($from -eq 'desk') { 'your session was disconnected at the desk itself (switching user, or signing in there), so it stays for whoever is there' }
                   else { "Windows' log doesn't say where your session was disconnected from" }
            Save-ConsoleReturnState $Root $state 'left' $why
            return
        }
        $now = Get-UnixNow
        $state.runs = @($state.runs | Where-Object { $_ -gt $now - 3600 })
        if ($state.runs.Count -ge $script:ConsoleReturnPerHour) {
            if ($state.capped -lt $now - 3600) {   # said once an hour, not on every event
                Write-ConsoleReturnAudit $Root 'refused' "Already put your session back $($state.runs.Count) times in the last hour, so it stays disconnected."
                $state.capped = $now
            }
            Save-ConsoleReturnState $Root $state 'capped' "$($script:ConsoleReturnPerHour) times in the last hour already"
            return
        }
        $state.runs = @($state.runs) + @($now)
        Save-ConsoleReturnState $Root $state 'reattaching' $plan.why
        $out = Invoke-Reattach -Id $plan.id -User $user
        if ($out.status -eq 'skipped') { $state.runs = @($state.runs | Where-Object { $_ -ne $now }) }
        else { Write-ConsoleReturnAudit $Root $out.status $out.summary $out.details }
        if ($out.switch_off) { $state.disabled = 'it couldn''t lock your session on ' + (Get-Date -Format 'ddd MMM d h:mm tt') }
        Save-ConsoleReturnState $Root $state $out.status $out.summary
    } finally { Exit-Lock $lock }
}

# ------------------------------------------------------------------------------------------------ main
function Invoke-Main {
    param([string]$Root = (Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'BasilAdmin'))
    $ErrorActionPreference = 'Stop'
    $env:PSModulePath = Join-Path $PSHOME 'Modules'   # Windows' own modules only, never one from a user's folder
    $inbox = Join-Path $Root 'inbox'
    $claimed = @()
    # take every waiting request, one instance at a time, so two runs never take the same one
    $lock = Enter-Lock 'Global\BasilAdminHelperClaim' 30000
    try {
        foreach ($f in @(Get-ChildItem -LiteralPath $inbox -File -ErrorAction Stop | Sort-Object LastWriteTimeUtc)) {
            if ($f.Extension -ne '.json') {
                if ($f.LastWriteTimeUtc -lt (Get-Date).ToUniversalTime().AddHours(-1)) { Remove-Item -LiteralPath $f.FullName -Force -ErrorAction SilentlyContinue }
                continue
            }
            $r = Read-Request -File $f -Now (Get-UnixNow)
            Remove-Item -LiteralPath $f.FullName -Force -ErrorAction SilentlyContinue
            $claimed += , $r
        }
    } finally { Exit-Lock $lock }
    foreach ($r in $claimed) {
        try { Invoke-Request -Root $Root -R $r }
        catch { try { Write-Audit $Root @{ id = [string]$r.id; action = [string]$r.action; origin = 'inbox'; status = 'error'; summary = (Get-ShortError $_) } } catch { } }
    }
    # results older than a week go
    $cutoff = (Get-Date).AddDays(-7)
    Get-ChildItem -LiteralPath (Join-Path $Root 'results') -File -ErrorAction SilentlyContinue |
        Where-Object { $_.LastWriteTime -lt $cutoff } | Remove-Item -Force -ErrorAction SilentlyContinue
}

if ($MyInvocation.InvocationName -ne '.') {
    try {
        if ($Mode -eq 'console_return') {
            $out = Invoke-ConsoleReturn -DryRun:$DryRun
            if ($DryRun) { $out | ConvertTo-Json -Compress }
        } else { Invoke-Main }
        exit 0
    } catch { exit 1 }
}
