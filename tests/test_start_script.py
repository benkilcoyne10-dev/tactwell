from pathlib import Path

SCRIPT = (Path(__file__).parents[1] / "start.ps1").read_text(encoding="utf-8")


def test_a_failed_pip_install_stops_before_the_done_marker() -> None:
    install = SCRIPT.index('pip install -e')
    marker = SCRIPT.index("New-Item -ItemType File -Path $marker")
    assert "if ($LASTEXITCODE -ne 0) { throw" in SCRIPT[install:marker]


def test_the_hud_build_runs_only_after_a_good_npm_ci() -> None:
    ci = SCRIPT.index("npm ci")
    build = SCRIPT.index("npm run build")
    assert ci < build and 'if ($LASTEXITCODE -ne 0) { Pop-Location; throw "npm ci failed' in SCRIPT[ci:build]
