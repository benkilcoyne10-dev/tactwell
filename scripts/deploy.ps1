# Pull new commits from origin/main, test them, and restart Basil only if everything passes.
# Run by the "Basil deploy" scheduled task every 10 minutes while the user is logged in.
# Each run appends one line to data\deploy.log.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
$py = Join-Path $repo '.venv\Scripts\python.exe'
$log = Join-Path $repo 'data\deploy.log'

function Write-Result([string]$text) {
    Add-Content -Encoding utf8 -Path $log -Value ("{0}  {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $text)
}
function Invoke-Step([string]$name, [scriptblock]$step) {
    # PowerShell 5.1 turns native stderr text into a terminating error under 'Stop'; only the exit code decides here.
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { & $step *>> (Join-Path $repo 'data\deploy-last-run.txt') } finally { $ErrorActionPreference = $old }
    if ($LASTEXITCODE -ne 0) { throw "$name failed (exit $LASTEXITCODE)" }
}
# The user's approval for ONE exact commit lives outside the repo; nothing from a commit runs before it matches.
$deployDir = if ($env:BASIL_DEPLOY_DIR) { $env:BASIL_DEPLOY_DIR } else { 'C:\Users\user\basil-deploy' }
function Write-Once([string]$text) {   # same line twice in a row is logged once (the task runs every 10 minutes)
    $last = if (Test-Path $log) { (Get-Content $log -Tail 1) -replace '^\S+ \S+  ','' } else { '' }
    if ($last -ne $text) { Write-Result $text }
}

try {
    # The user's rule: no restarts or heavy work while he games.
    $game = "$env:BASIL_GAME_EXE" -replace '\.exe$', ''
    if ($game -and (Get-Process -Name $game -ErrorAction SilentlyContinue)) { Write-Result 'skip: game running'; exit 0 }

    # 1. Never deploy over uncommitted work.
    if (git status --porcelain) { Write-Result 'skip: uncommitted changes'; exit 0 }

    # 2. Anything new?
    git fetch --quiet origin
    if ($LASTEXITCODE -ne 0) { Write-Result 'skip: fetch failed'; exit 0 }
    if ((git rev-list --count 'HEAD..origin/main') -eq '0') { exit 0 }   # nothing new: no log line

    # 2b. The user's approval for one exact commit (a file outside the repo: "<40-char sha> <note>"). No file, no deploy.
    $approvedFile = Join-Path $deployDir 'approved.txt'
    if (-not (Test-Path $approvedFile)) { Write-Once "waiting: new commits on origin/main, no approval file"; exit 0 }
    $line = Get-Content $approvedFile | Where-Object { $_.Trim() -and -not $_.StartsWith('#') } | Select-Object -First 1
    $want = if ($line) { ($line.Trim() -split '\s+')[0].ToLower() } else { '' }
    if ($want -notmatch '^[0-9a-f]{40}$') { Write-Once "waiting: approval file is not a full 40-character commit id"; exit 0 }
    git rev-parse --verify --quiet "$want^{commit}" | Out-Null   # --quiet: no stderr, which Stop would turn into an error
    if ($LASTEXITCODE -ne 0) { Write-Once "waiting: approved commit $($want.Substring(0,7)) is not fetched"; exit 0 }
    git merge-base --is-ancestor $want origin/main
    if ($LASTEXITCODE -ne 0) { Write-Once "waiting: approved commit $($want.Substring(0,7)) is not on origin/main"; exit 0 }
    git merge-base --is-ancestor HEAD $want
    if ($LASTEXITCODE -ne 0) { Write-Once "waiting: approved commit $($want.Substring(0,7)) does not follow what is deployed"; exit 0 }
    if ((git rev-parse HEAD) -eq $want) { Write-Once "approved commit $($want.Substring(0,7)) is already deployed"; exit 0 }

    # 3. Remember where we were, then fast-forward to exactly the approved commit (not the branch tip), hooks off.
    $before = git rev-parse HEAD
    Set-Content -Encoding utf8 -Path (Join-Path $repo 'data\deploy-last-run.txt') -Value "run $(Get-Date -Format s) from $before to $want"
    git -c core.hooksPath=NUL merge --ff-only --quiet $want
    if ($LASTEXITCODE -ne 0) { Write-Result "skip: not a fast-forward to $($want.Substring(0,7)) (still at $($before.Substring(0,7)))"; exit 0 }
    Move-Item -Force $approvedFile (Join-Path $deployDir "approved-used-$($want.Substring(0,7)).txt")   # one use only
    $after = git rev-parse HEAD
    $changed = git diff --name-only $before $after

    try {
        # 4. Install and test.
        Invoke-Step 'pip install' { & $py -m pip install -e '.[dev]' --quiet }
        Invoke-Step 'pytest' { & $py -m pytest -q }
        # 5. Rebuild the dashboard only if it changed.
        if ($changed | Where-Object { $_ -like 'hud/*' }) {
            Push-Location hud
            try {
                Invoke-Step 'npm ci' { npm ci --silent }
                Invoke-Step 'npm run build' { npm run build --silent }
            } finally { Pop-Location }
        }
    } catch {
        # 6. Go back; the running Basil is untouched. The tree was clean at step 1, so nothing of the user's is lost.
        $why = $_.Exception.Message
        git -c core.hooksPath=NUL reset --hard --quiet $before
        if ($changed -contains 'pyproject.toml') { & $py -m pip install -e '.[dev]' --quiet *> $null }
        Write-Result "FAILED $($after.Substring(0,7)): $why. Back at $($before.Substring(0,7)). Basil not restarted."
        exit 1
    }

    # 7. Restart Basil: end him, and his supervisor starts the new code with its output in data\logs\basil.log.
    #    A supervisor that's already running does that within seconds, and the one started here exits at once;
    #    with none running, this one takes over. Never a bare "basil serve": nothing would log or watch it.
    #    Not while the user is talking to him (Dec 14: a restart cut off a reply): waits for quiet, 10 minutes at most.
    & $py -m basil.supervise wait-quiet | Out-Null
    Get-CimInstance Win32_Process |
        Where-Object { $_.CommandLine -match '-m basil serve' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 3
    Start-Process -FilePath (Join-Path $repo '.venv\Scripts\pythonw.exe') -ArgumentList '-m', 'basil.supervise' -WorkingDirectory $repo
    Write-Result "OK $($before.Substring(0,7)) -> $($after.Substring(0,7)). Basil restarted."
} catch {
    Write-Result "ERROR: $($_.Exception.Message)"
    exit 1
}
