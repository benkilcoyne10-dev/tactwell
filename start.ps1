# Set up (first run) and start Tactwell on Windows.
# Run from PowerShell:  .\start.ps1
# If scripts are blocked:  powershell -ExecutionPolicy Bypass -File .\start.ps1
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

# A one-zip release starts only after Install Tactwell.cmd recorded agreement to its terms.
if ((Test-Path "runtime\python\python.exe") -and -not (Test-Path "installer\terms-accepted.txt")) {
    Write-Host "Double-click Install Tactwell.cmd first: it asks you to agree to the terms."
    exit 2
}

$py = if (Get-Command py -ErrorAction SilentlyContinue) { "py" } else { "python" }
if (-not (Test-Path ".venv")) {
    Write-Host "Creating .venv"
    if ($py -eq "py") { & py -3 -m venv .venv } else { & python -m venv .venv }
}
$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

$marker = ".venv\.installed"
if (-not (Test-Path $marker) -or ((Get-Item "pyproject.toml").LastWriteTime -gt (Get-Item $marker).LastWriteTime)) {
    & $venvPython -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw "pip could not update itself (see above). Fix it and run .\start.ps1 again." }
    & $venvPython -m pip install -e "."
    if ($LASTEXITCODE -ne 0) { throw "The Python install failed (see above). Fix it and run .\start.ps1 again." }
    New-Item -ItemType File -Path $marker -Force | Out-Null
}

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Made .env from .env.example. Put your ANTHROPIC_API_KEY in it."
}

if (-not (Test-Path "hud\dist\index.html")) {
    if (Get-Command npm -ErrorAction SilentlyContinue) {
        Push-Location hud
        npm ci
        if ($LASTEXITCODE -ne 0) { Pop-Location; throw "npm ci failed (see above)." }
        npm run build
        if ($LASTEXITCODE -ne 0) { Pop-Location; throw "The HUD build failed (see above)." }
        Pop-Location
    } else {
        Write-Host "Node.js isn't installed, so the HUD wasn't built. Tactwell still works in the terminal: python -m basil chat"
    }
}

& $venvPython -m basil doctor
& $venvPython -m basil serve @args
