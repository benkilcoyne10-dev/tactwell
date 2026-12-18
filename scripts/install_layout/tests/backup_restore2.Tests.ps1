# Pester 3/4/5 tests for backup2.ps1 and restore2.ps1 (the D11-29 tests plus two layout cases). They build fake install folders in $TestDrive (a temp
# folder Pester removes afterwards). NOT RUN: there is no PowerShell on the machine that wrote them.
# Run on Windows:  Invoke-Pester .\tests\backup_restore.Tests.ps1

$here = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
. (Join-Path $here 'backup2.ps1') -Root $TestDrive
. (Join-Path $here 'restore2.ps1') -Backup 'none' -Root $TestDrive

function New-FakeInstall([string]$Root, [string]$Version, [bool]$WithData) {
    $files = @{ 'app\VERSION' = $Version; 'app\main.py' = 'code' }
    if ($WithData) {
        $files['.env'] = ("MODEL=llama3.2`nCLOUD_API_" + "KEY=abc" + "123123`n")
        $files['data\settings.json'] = '{"theme":"dark"}'
        $files['data\memory\m1.json'] = '{"note":"likes tea"}'
        $files['data\reminders\r.json'] = '[]'
        $files['voices\profile.bin'] = 'voice'
        $files['data\logs\app.log'] = 'log'
    }
    foreach ($k in $files.Keys) {
        $p = Join-Path $Root $k
        [void](New-Item -ItemType Directory -Path (Split-Path -Parent $p) -Force)
        [System.IO.File]::WriteAllText($p, $files[$k])
    }
}

Describe 'backup and restore' {
    BeforeEach {
        $script:Old = Join-Path $TestDrive ('old' + [guid]::NewGuid().ToString('N'))
        $script:New = Join-Path $TestDrive ('new' + [guid]::NewGuid().ToString('N'))
        $script:Out = Join-Path $TestDrive ('out' + [guid]::NewGuid().ToString('N'))
        New-FakeInstall $script:Old '0.2.0' $true
        New-FakeInstall $script:New '0.2.0' $false
        $script:Map = Get-BkMap (Join-Path $here 'backup-map2.json')
        Mock Show-BkLine {}
        Mock Show-RsLine {}
        Mock Test-BkAppRunning { $false }
        Mock Test-RsAppRunning { $false }
        Mock Get-BkStamp { '20261210-090000' }
        Mock Get-RsStamp { '20261210-091500' }
        $script:Zip = Join-Path $script:Out 'user-data-backup-20261210-090000.zip'
    }

    It 'makes one zip, a checksum file, and leaves key values out' {
        Invoke-BkBackup $script:Old $script:Map $script:Out $false | Should Be 0
        Test-Path $script:Zip | Should Be $true
        Test-Path ($script:Zip + '.sha256') | Should Be $true
        $z = [System.IO.Compression.ZipFile]::OpenRead($script:Zip)
        try { $names = @($z.Entries | ForEach-Object { $_.FullName }) } finally { $z.Dispose() }
        $names -contains 'manifest.json' | Should Be $true
        $names -contains 'files/data/memory/m1.json' | Should Be $true
        $names -contains 'files/app/main.py' | Should Be $false
        ($names -join ' ').Contains('\') | Should Be $false
    }

    It 'round trip into a fresh install' {
        Invoke-BkBackup $script:Old $script:Map $script:Out $false | Should Be 0
        Invoke-RsRestore $script:Zip $script:New (Get-RsMap (Join-Path $here 'backup-map2.json')) $false | Should Be 0
        Get-Content -Raw (Join-Path $script:New 'data\memory\m1.json') | Should Be '{"note":"likes tea"}'
        (Get-Content -Raw (Join-Path $script:New '.env')).Contains('abc123123') | Should Be $false
    }

    It 'refuses another version unless asked' {
        Invoke-BkBackup $script:Old $script:Map $script:Out $false | Should Be 0
        [System.IO.File]::WriteAllText((Join-Path $script:New 'app\VERSION'), '0.3.0')
        $m = Get-RsMap (Join-Path $here 'backup-map2.json')
        Invoke-RsRestore $script:Zip $script:New $m $false | Should Be 3
        Test-Path (Join-Path $script:New 'data') | Should Be $false
        Invoke-RsRestore $script:Zip $script:New $m $true | Should Be 0
    }

    It 'refuses a changed zip' {
        Invoke-BkBackup $script:Old $script:Map $script:Out $false | Should Be 0
        [System.IO.File]::AppendAllText($script:Zip, 'x')
        Invoke-RsRestore $script:Zip $script:New (Get-RsMap (Join-Path $here 'backup-map2.json')) $false | Should Be 4
    }

    It 'refuses to overwrite different user data' {
        Invoke-BkBackup $script:Old $script:Map $script:Out $false | Should Be 0
        New-Item -ItemType Directory -Path (Join-Path $script:New 'data\memory') -Force | Out-Null
        [System.IO.File]::WriteAllText((Join-Path $script:New 'data\memory\m1.json'), 'mine')
        Invoke-RsRestore $script:Zip $script:New (Get-RsMap (Join-Path $here 'backup-map2.json')) $false | Should Be 5
        Get-Content -Raw (Join-Path $script:New 'data\memory\m1.json') | Should Be 'mine'
    }

    It 'refuses while the app is running' {
        Mock Test-BkAppRunning { $true }
        Invoke-BkBackup $script:Old $script:Map $script:Out $false | Should Be 2
        Test-Path $script:Out | Should Be $false
    }

    It 'reads an old-layout install and writes new-layout paths in the zip' {
        $o = Join-Path $TestDrive ('o' + [guid]::NewGuid().ToString('N'))
        New-FakeInstall $o '0.2.0' $false
        foreach ($k in @('data\memory\m1.json', 'voices\profile.bin')) {
            $p = Join-Path $o ('app\' + $k)
            [void](New-Item -ItemType Directory -Path (Split-Path -Parent $p) -Force)
            [System.IO.File]::WriteAllText($p, 'x')
        }
        Invoke-BkBackup $o $script:Map $script:Out $false | Should Be 0
        $zip = Get-ChildItem -Path $script:Out -Filter '*.zip' | Select-Object -First 1
        $z = [System.IO.Compression.ZipFile]::OpenRead($zip.FullName)
        try { $names = @($z.Entries | ForEach-Object { $_.FullName }) } finally { $z.Dispose() }
        ($names -contains 'files/data/memory/m1.json') | Should Be $true
        ($names -contains 'files/app/data/memory/m1.json') | Should Be $false
    }

    It 'stops with exit 7 when user data is in two places' {
        [void](New-Item -ItemType Directory -Path (Join-Path $script:Old 'app\data') -Force)
        Invoke-BkBackup $script:Old $script:Map $script:Out $false | Should Be 7
        Test-Path $script:Out | Should Be $false
    }
}
