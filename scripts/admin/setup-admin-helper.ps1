<#
.SYNOPSIS
    One-time setup for Basil's admin helper and Remote Desktop over Tailscale. One UAC prompt, and it's yours.

.DESCRIPTION
    Run it from a normal PowerShell window (not "Run as administrator"):

        powershell -NoProfile -ExecutionPolicy Bypass -File C:\Users\user\basil\scripts\admin\setup-admin-helper.ps1

    It asks Windows for administrator rights once, then:
      1. copies basil-admin-helper.ps1 to C:\Program Files\BasilAdmin\, owned by Administrators, where only
         SYSTEM and Administrators can change it (so nothing running as you can rewrite what runs as SYSTEM);
      2. makes C:\ProgramData\BasilAdmin\: inbox\ (your account may add request files, nothing else), results\
         and audit.jsonl (only SYSTEM and Administrators write; you can read);
      3. registers the scheduled task \Basil\AdminHelper: runs the helper as SYSTEM, has no trigger, and your
         account may start it but not change or delete it;
      4. registers \Basil\ConsoleReturn and \Basil\LockScreen. When Windows logs that a session was disconnected
         (you closed Remote Desktop), the helper checks the sessions itself. Only if yours is disconnected and
         nobody else is around does it put your session back on the desk screen and lock it, so Basil can hear and
         speak there again. Your account can read both tasks but not start or change them. Skip with
         -NoConsoleReturn;
      5. the first time only, turns Remote Desktop on for your tailnet only: Network Level Authentication required,
         Windows' own Remote Desktop firewall rules (which open it to every network) off, and one rule per protocol
         that admits only tailnet addresses on the Tailscale adapter. Skip with -NoRemoteDesktop; Basil can turn it
         on later. Running setup again (to install a newer helper) leaves Remote Desktop as it is;
      6. runs the helper's self-test through the same path Basil uses, from your normal account, and shows it.

    -Uninstall removes the tasks, the helper and Basil's firewall rules, and turns Remote Desktop off. The audit
    log stays in C:\ProgramData\BasilAdmin\ unless you add -Purge.

    Kept to plain ASCII on purpose: Windows PowerShell 5.1 reads a file without a byte-order mark as ANSI.
#>
[CmdletBinding()]
param(
    [switch]$NoRemoteDesktop,
    [switch]$NoConsoleReturn,
    [switch]$Uninstall,
    [switch]$Purge,
    [switch]$Elevated,
    [string]$UserSid = ''
)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$TaskFolder = '\Basil'
$TaskName = 'AdminHelper'
$TaskPath = '\Basil\AdminHelper'
$ReturnTaskName = 'ConsoleReturn'   # back to the desk screen after Remote Desktop (Windows' disconnect event starts it)
$LockTaskName = 'LockScreen'        # locks your session from inside it; only the helper starts it
$HelperName = 'basil-admin-helper.ps1'
$ProgramDir = Join-Path $env:ProgramFiles 'BasilAdmin'
$DataDir = Join-Path $env:ProgramData 'BasilAdmin'
$Source = Join-Path (Split-Path -Parent $PSCommandPath) $HelperName
$PowerShellExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$Schtasks = Join-Path $env:SystemRoot 'System32\schtasks.exe'
$Icacls = Join-Path $env:SystemRoot 'System32\icacls.exe'
# what the elevated half saw, for the normal window to show: in the data folder, where only administrators write and you
# can read (never in TEMP, a folder your account controls, so an administrator's write there could land anywhere)
$SetupLog = Join-Path $DataDir 'setup-log.txt'
$SidSystem = 'S-1-5-18'
$SidAdmins = 'S-1-5-32-544'
$SidUsers = 'S-1-5-32-545'
$SidCreatorOwner = 'S-1-3-0'
$SidTrustedInstaller = 'S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464'

function Test-IsAdmin {
    $me = [System.Security.Principal.WindowsIdentity]::GetCurrent()
    return (New-Object System.Security.Principal.WindowsPrincipal($me)).IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Send-SelfTest {
    # the path Basil uses: a request file in the inbox, then schtasks /Run, then the result file
    param([int]$WaitSeconds = 45)
    $inbox = Join-Path $DataDir 'inbox'
    $id = [guid]::NewGuid().ToString('N')
    $now = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0
    $body = [ordered]@{ v = 1; id = $id; action = 'selftest'; params = @{}; requested_at = $now; by = 'setup'; confirmed = @{ source = 'setup' } }
    $part = Join-Path $inbox "$id.part"
    [System.IO.File]::WriteAllText($part, ($body | ConvertTo-Json -Compress), (New-Object System.Text.UTF8Encoding($false)))
    Move-Item -LiteralPath $part -Destination (Join-Path $inbox "$id.json")
    $said = & $Schtasks /Run /TN $TaskPath 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Host ("  The task wouldn't start: " + (($said | Out-String).Trim()))
        Remove-Item -LiteralPath (Join-Path $inbox "$id.json") -Force -ErrorAction SilentlyContinue
        return $null
    }
    $file = Join-Path (Join-Path $DataDir 'results') "$id.json"
    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-Path -LiteralPath $file) {
            try {
                $r = Get-Content -LiteralPath $file -Raw | ConvertFrom-Json
                if ([string]$r.status -ne 'running') { return $r }
            } catch { }
        }
        Start-Sleep -Milliseconds 500
    }
    return $null
}

# ================================================================================ the normal (not elevated) half
if (-not $Elevated) {
    if (-not $Uninstall -and -not (Test-Path -LiteralPath $Source)) { Write-Host "Can't find $Source."; exit 1 }
    $sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"{0}"' -f $PSCommandPath), '-Elevated', '-UserSid', $sid)
    if ($NoRemoteDesktop) { $argList += '-NoRemoteDesktop' }
    if ($NoConsoleReturn) { $argList += '-NoConsoleReturn' }
    if ($Uninstall) { $argList += '-Uninstall' }
    if ($Purge) { $argList += '-Purge' }
    $askedAt = (Get-Date).AddSeconds(-2)   # only a log the elevated half writes now is shown (you can't delete the old one)
    Write-Host 'Windows will ask for administrator rights once (the UAC prompt). That yes is yours to give.'
    try { $p = Start-Process -FilePath $PowerShellExe -ArgumentList $argList -Verb RunAs -Wait -PassThru }
    catch { Write-Host 'No administrator yes, so nothing was changed.'; exit 1 }
    if ((Test-Path -LiteralPath $SetupLog) -and (Get-Item -LiteralPath $SetupLog).LastWriteTime -ge $askedAt) {
        Get-Content -LiteralPath $SetupLog | ForEach-Object { Write-Host $_ }
    }
    if ($p.ExitCode -ne 0) { Write-Host "Setup stopped (exit $($p.ExitCode))."; exit $p.ExitCode }
    if ($Uninstall) { exit 0 }
    Write-Host ''
    Write-Host 'Checking the path Basil uses, from this normal window (no admin rights)...'
    $r = Send-SelfTest
    if ($null -eq $r) {
        Write-Host "The helper didn't answer within 45 seconds. Basil can't use it yet; tell Claude what this window says."
        exit 2
    }
    Write-Host ("  {0}: {1}" -f $r.status, $r.summary)
    if ([string]$r.status -ne 'done') { exit 3 }
    if (Test-IsAdmin) { Write-Host '  (This window is elevated, so Basil will confirm the no-admin path the first time he uses it.)' }
    Write-Host ''
    Write-Host 'Done. Basil can make the admin changes on his list, each one after your yes.'
    exit 0
}

# ================================================================================ the elevated half
$lines = New-Object System.Collections.Generic.List[string]
function Say { param([string]$Text) Write-Host $Text; $lines.Add($Text) }

function Invoke-Icacls {
    # judged by its exit code: in Windows PowerShell 5.1 a native command's stderr would otherwise throw here
    $ErrorActionPreference = 'Continue'
    $out = & $Icacls @args 2>&1
    if ($LASTEXITCODE -ne 0) { throw ("icacls {0} failed: {1}" -f ($args -join ' '), (($out | Out-String).Trim())) }
}

function Assert-OnlyAdminsWrite {
    # nobody but SYSTEM, Administrators and TrustedInstaller may own it or write to it
    param([string]$Path)
    $trusted = @($SidSystem, $SidAdmins, $SidTrustedInstaller)
    $acl = Get-Acl -LiteralPath $Path
    $owner = $acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value
    if ($trusted -notcontains $owner) { throw "$Path is owned by $owner, not Administrators." }
    foreach ($ace in $acl.Access) {
        if ([string]$ace.AccessControlType -ne 'Allow') { continue }
        $sid = $ace.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value
        if ($trusted -contains $sid) { continue }
        if (([int64]$ace.FileSystemRights -band 0x500D0156) -ne 0) { throw "$Path lets $sid write to it." }
    }
}

function Install-HelperFiles {
    New-Item -ItemType Directory -Path $ProgramDir -Force | Out-Null
    # an explicit ACL, not Program Files' inherited one: its CREATOR OWNER entry would hand you (the creator) full
    # control of the folder, and anything running as you could then rewrite the script that runs as SYSTEM
    Invoke-Icacls $ProgramDir '/inheritance:r' '/grant:r' "*${SidSystem}:(OI)(CI)F" "*${SidAdmins}:(OI)(CI)F" "*${SidUsers}:(OI)(CI)RX"
    $dest = Join-Path $ProgramDir $HelperName
    Copy-Item -LiteralPath $Source -Destination $dest -Force
    Unblock-File -LiteralPath $dest
    Invoke-Icacls $dest '/reset'
    Invoke-Icacls $ProgramDir '/setowner' "*$SidAdmins" '/T' '/C'
    Assert-OnlyAdminsWrite $ProgramDir
    Assert-OnlyAdminsWrite $dest
    Say "  Helper: $dest (owned by Administrators; only SYSTEM and Administrators can change it)"
}

function Assert-PlainFolder {
    # a real folder that only SYSTEM, Administrators or TrustedInstaller owns, never a junction or link: any account
    # may make folders in ProgramData, and icacls follows a junction, so a folder someone else made could aim the
    # grants below (and the helper's clean-up, which runs as SYSTEM) at any folder on the PC
    param([string]$Path)
    $item = Get-Item -LiteralPath $Path -Force
    if (-not $item.PSIsContainer -or ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) {
        throw "$Path is a link or a file, not a folder. Nothing was changed; delete it and run the setup again."
    }
    $owner = (Get-Acl -LiteralPath $Path).GetOwner([System.Security.Principal.SecurityIdentifier]).Value
    if (@($SidSystem, $SidAdmins, $SidTrustedInstaller) -notcontains $owner) {
        throw "$Path was made by $owner, not by an administrator. Nothing was changed; delete it and run the setup again."
    }
}

function Install-DataFolders {
    $inbox = Join-Path $DataDir 'inbox'
    $results = Join-Path $DataDir 'results'
    if (Test-Path -LiteralPath $DataDir) { Assert-PlainFolder $DataDir }
    else { New-Item -ItemType Directory -Path $DataDir | Out-Null }
    # locked first, so nobody can add an inbox or results of their own while the rest is set up
    Invoke-Icacls $DataDir '/inheritance:r' '/grant:r' "*${SidSystem}:(OI)(CI)F" "*${SidAdmins}:(OI)(CI)F" "*${UserSid}:(OI)(CI)RX"
    Invoke-Icacls $DataDir '/setowner' "*$SidAdmins"
    foreach ($d in @($inbox, $results)) {
        if (Test-Path -LiteralPath $d) { Assert-PlainFolder $d } else { New-Item -ItemType Directory -Path $d | Out-Null }
    }
    Invoke-Icacls $results '/reset' '/T' '/C'
    Invoke-Icacls $inbox '/reset' '/T' '/C'
    # add files, and change only the files you added; no folders (so no junctions), nothing else
    Invoke-Icacls $inbox '/grant' "*${UserSid}:(WD)" "*${SidCreatorOwner}:(OI)(IO)M"
    Invoke-Icacls $DataDir '/setowner' "*$SidAdmins" '/T' '/C'
    Assert-OnlyAdminsWrite $DataDir
    Assert-OnlyAdminsWrite $results
    Say "  Requests: $inbox (you may add files); results and audit log: $DataDir (only SYSTEM and Administrators write)"
}

function Register-HelperTask {
    $helper = Join-Path $ProgramDir $HelperName
    $xml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>Basil admin setup</Author>
    <Description>Basil's admin helper: the fixed list of admin actions the user approves in Basil, one at a time. No trigger: Basil starts it after the user's yes.</Description>
    <URI>$TaskPath</URI>
  </RegistrationInfo>
  <Triggers />
  <Principals>
    <Principal id="Author">
      <UserId>S-1-5-18</UserId>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>Parallel</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>false</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT4H</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>$PowerShellExe</Command>
      <Arguments>-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$helper"</Arguments>
    </Exec>
  </Actions>
</Task>
"@
    # SYSTEM and Administrators: everything. You: read and run (start it), never change or delete it.
    $taskSddl = "D:(A;;FA;;;SY)(A;;FA;;;BA)(A;;FRFX;;;$UserSid)"
    $svc = New-Object -ComObject 'Schedule.Service'
    $svc.Connect()
    $folder = $null
    try { $folder = $svc.GetFolder($TaskFolder) }
    catch { $folder = $svc.GetFolder('\').CreateFolder('Basil', "D:(A;;FA;;;SY)(A;;FA;;;BA)(A;;FR;;;$UserSid)") }
    # 6 = create or update; 5 = service account (SYSTEM)
    [void]$folder.RegisterTask($TaskName, $xml, 6, 'SYSTEM', $null, 5, $taskSddl)
    $actual = $folder.GetTask($TaskName).GetSecurityDescriptor(4)
    if ($actual -notmatch [regex]::Escape($UserSid)) { throw "The task's permissions didn't take: $actual" }
    if ($actual -match "\(A;[^;]*;[^;]*(FA|FW|GA|GW|WD|WO)[^;]*;;;$([regex]::Escape($UserSid))\)") {
        throw "The task would let your account change it: $actual"
    }
    Say "  Task: $TaskPath runs the helper as SYSTEM, has no trigger; your account may start it, not change it."
}

function Get-AccountName {
    # your account as Windows names it (this PC\user), from the SID the normal half passed
    return ([System.Security.Principal.SecurityIdentifier]$UserSid).Translate([System.Security.Principal.NTAccount]).Value
}

function Get-RemoteDesktopOn {
    try { return ([int](Get-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server' -ErrorAction Stop).fDenyTSConnections -eq 0) }
    catch { return $false }
}

function Register-ConsoleReturnTasks {
    # \Basil\LockScreen locks your session from inside it (LockWorkStation only locks the session it runs in), and
    # only the helper starts it. \Basil\ConsoleReturn runs the helper as SYSTEM when Windows logs "session
    # disconnected"; the event only wakes it, and the helper judges the real sessions before it moves anything.
    $helper = Join-Path $ProgramDir $HelperName
    $rundll = Join-Path $env:SystemRoot 'System32\rundll32.exe'
    $lockXml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>Basil admin setup</Author>
    <Description>Locks the user's session. Only Basil's admin helper starts it, right after it puts his session back on the desk screen after Remote Desktop.</Description>
    <URI>\Basil\$LockTaskName</URI>
  </RegistrationInfo>
  <Triggers />
  <Principals>
    <Principal id="Author">
      <UserId>$UserSid</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>Parallel</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>false</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>true</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT1M</ExecutionTimeLimit>
    <Priority>4</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>$rundll</Command>
      <Arguments>user32.dll,LockWorkStation</Arguments>
    </Exec>
  </Actions>
</Task>
"@
    $returnXml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>Basil admin setup</Author>
    <Description>After a Remote Desktop session ends, puts the user's session back on the desk screen and locks it, so Basil can hear and speak there again. Only Windows' "session disconnected" event starts it; the helper checks the sessions itself and never moves one that's in use.</Description>
    <URI>\Basil\$ReturnTaskName</URI>
  </RegistrationInfo>
  <Triggers>
    <EventTrigger>
      <Enabled>true</Enabled>
      <Subscription>&lt;QueryList&gt;&lt;Query Id="0" Path="Microsoft-Windows-TerminalServices-LocalSessionManager/Operational"&gt;&lt;Select Path="Microsoft-Windows-TerminalServices-LocalSessionManager/Operational"&gt;*[System[Provider[@Name='Microsoft-Windows-TerminalServices-LocalSessionManager'] and EventID=24]]&lt;/Select&gt;&lt;/Query&gt;&lt;/QueryList&gt;</Subscription>
    </EventTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>S-1-5-18</UserId>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>Queue</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>false</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>false</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT5M</ExecutionTimeLimit>
    <Priority>4</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>$PowerShellExe</Command>
      <Arguments>-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$helper" -Mode console_return</Arguments>
    </Exec>
  </Actions>
</Task>
"@
    # SYSTEM and Administrators: everything. You: read only (Garlic checks them); neither one is yours to start.
    $sddl = "D:(A;;FA;;;SY)(A;;FA;;;BA)(A;;FR;;;$UserSid)"
    $svc = New-Object -ComObject 'Schedule.Service'
    $svc.Connect()
    $folder = $svc.GetFolder($TaskFolder)
    # 6 = create or update; 3 = your own interactive token (it runs only inside your signed-in session); 5 = SYSTEM
    [void]$folder.RegisterTask($LockTaskName, $lockXml, 6, (Get-AccountName), $null, 3, $sddl)
    [void]$folder.RegisterTask($ReturnTaskName, $returnXml, 6, 'SYSTEM', $null, 5, $sddl)
    foreach ($name in @($LockTaskName, $ReturnTaskName)) {
        $actual = $folder.GetTask($name).GetSecurityDescriptor(4)
        if ($actual -notmatch [regex]::Escape($UserSid)) { throw "The permissions on \Basil\$name didn't take: $actual" }
        if ($actual -match "\(A;[^;]*;[^;]*(FA|FW|FX|GA|GW|GX|WD|WO)[^;]*;;;$([regex]::Escape($UserSid))\)") {
            throw "\Basil\$name would let your account start or change it: $actual"
        }
    }
    Say "  Back to the desk screen after Remote Desktop: \Basil\$ReturnTaskName (SYSTEM; only Windows' disconnect event starts it) and \Basil\$LockTaskName (locks your session from inside it). Your account can read them, not start or change them."
}

function Remove-ConsoleReturnTasks {
    try {
        $svc = New-Object -ComObject 'Schedule.Service'
        $svc.Connect()
        $folder = $svc.GetFolder($TaskFolder)
        foreach ($name in @($ReturnTaskName, $LockTaskName)) { try { $folder.DeleteTask($name, 0) } catch { } }
    } catch { }
}

function Write-InstalledInfo {
    $dest = Join-Path $ProgramDir $HelperName
    $version = ''
    $m = Select-String -LiteralPath $dest -Pattern "HelperVersion = '([^']+)'" | Select-Object -First 1
    if ($null -ne $m) { $version = $m.Matches[0].Groups[1].Value }
    # whose session the helper may put back on the desk screen (it reads this file; only administrators write it)
    $back = $false
    if (-not $NoConsoleReturn) { $back = [ordered]@{ user = ((Get-AccountName) -split '\\')[-1]; sid = $UserSid } }
    $info = [ordered]@{
        version        = $version
        sha256         = (Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash.ToLower()
        installed_at   = (Get-Date).ToString('o')
        task           = $TaskPath
        helper         = $dest
        remote_desktop = [bool](Get-RemoteDesktopOn)
        console_return = $back
    }
    $path = Join-Path $DataDir 'installed.json'
    [System.IO.File]::WriteAllText($path, ($info | ConvertTo-Json -Compress), (New-Object System.Text.UTF8Encoding($false)))
    Invoke-Icacls $path '/setowner' "*$SidAdmins"
}

function Set-RemoteDesktopFromSetup {
    param([string]$State)
    . (Join-Path $ProgramDir $HelperName)   # the installed helper's functions, without running its main part
    $raw = Set-RemoteDesktop -State $State
    $out = @($raw) | Where-Object { $_ -is [hashtable] -and $_.ContainsKey('ok') } | Select-Object -Last 1
    $status = if ($out.ok) { 'done' } else { 'failed' }
    Write-Audit -Root $DataDir -Entry ([ordered]@{ id = ''; action = 'remote_desktop'; params = @{ state = $State }
            origin = 'setup'; by = 'setup'; confirmed = 'setup'; status = $status; summary = $out.summary })
    Say ("  Remote Desktop: " + $out.summary)
}

function Install-Everything {
    Say 'Basil admin helper setup'
    $upgrade = Test-Path -LiteralPath (Join-Path $DataDir 'installed.json')   # set up before: a newer helper
    Install-HelperFiles
    Install-DataFolders
    Register-HelperTask
    if ($NoConsoleReturn) {
        Remove-ConsoleReturnTasks
        Say '  Back to the desk screen after Remote Desktop: off (-NoConsoleReturn).'
    } else { Register-ConsoleReturnTasks }
    # a fresh start for it: switched on, nothing counted
    Remove-Item -LiteralPath (Join-Path $DataDir 'console-return.json') -Force -ErrorAction SilentlyContinue
    if ($upgrade) {
        $state = if (Get-RemoteDesktopOn) { 'on' } else { 'off' }
        Say "  Remote Desktop: left as it is ($state). Setup only turns it on the first time."
    } elseif ($NoRemoteDesktop) { Say '  Remote Desktop: left as it was (-NoRemoteDesktop). Basil can turn it on for your tailnet later.' }
    else { Set-RemoteDesktopFromSetup 'on' }
    Write-InstalledInfo
    $r = Send-SelfTest
    if ($null -eq $r) { throw "The helper didn't answer its self-test within 45 seconds." }
    Say ("  Self-test (as administrator): {0}: {1}" -f $r.status, $r.summary)
    if ([string]$r.status -ne 'done') { throw 'The self-test did not pass.' }
}

function Remove-Everything {
    Say 'Removing Basil admin helper'
    $helper = Join-Path $ProgramDir $HelperName
    if (Test-Path -LiteralPath $helper) { Set-RemoteDesktopFromSetup 'off' }
    else {
        Set-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server' -Name 'fDenyTSConnections' -Value 1 -Type DWord
        Say '  Remote Desktop: off.'
    }
    Get-NetFirewallRule -Group 'Basil' -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction SilentlyContinue
    Say "  Firewall: Basil's Remote Desktop rules removed."
    $svc = New-Object -ComObject 'Schedule.Service'
    $svc.Connect()
    try {
        $folder = $svc.GetFolder($TaskFolder)
        foreach ($name in @($TaskName, $ReturnTaskName, $LockTaskName)) { try { $folder.DeleteTask($name, 0) } catch { } }
        if ($folder.GetTasks(1).Count -eq 0) { $svc.GetFolder('\').DeleteFolder('Basil', 0) }
    } catch { }
    Say "  Tasks: $TaskPath, \Basil\$ReturnTaskName and \Basil\$LockTaskName removed."
    if (Test-Path -LiteralPath $ProgramDir) { Remove-Item -LiteralPath $ProgramDir -Recurse -Force }
    Say "  Helper: $ProgramDir removed."
    if ($Purge) {
        if (Test-Path -LiteralPath $DataDir) { Remove-Item -LiteralPath $DataDir -Recurse -Force }
        Say "  Audit log and requests: $DataDir removed."
    } elseif (Test-Path -LiteralPath $DataDir) {
        foreach ($name in @('inbox', 'results', 'installed.json', 'state.json', 'console-return.json')) {
            $p = Join-Path $DataDir $name
            if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force }
        }
        Say "  Audit log kept in $DataDir (add -Purge to remove it)."
    }
}

$code = 0
try {
    if (-not (Test-IsAdmin)) { throw 'This half needs administrator rights; run the script without -Elevated.' }
    if ($UserSid -notmatch '^S-1-5-21-\d+-\d+-\d+-\d+$') { throw 'Missing or odd -UserSid; run the script without -Elevated.' }
    if ($Uninstall) { Remove-Everything } else { Install-Everything }
} catch {
    Say ('FAILED: ' + $_.Exception.Message)
    $code = 1
} finally {
    try { Assert-PlainFolder $DataDir; [System.IO.File]::WriteAllLines($SetupLog, $lines) } catch { }
}
if ($code -ne 0) { Start-Sleep -Seconds 10 }   # long enough to read before the window closes
exit $code
