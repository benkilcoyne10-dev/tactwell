"""0.1.5: the one-step install. One run of Install Tactwell.cmd lists every optional part (natural voice, hands-free
mic, free local chat with tactwell-fast, Tailscale, start at sign-in, pairing a phone) with what it does and how big
it is, sets up the ones the user keeps, and ends with a QR code for the phone. Nothing installs unlisted, each part can
be left out, and after an update from 0.1.4 the parts still missing are offered once.

Read from the scripts here; the PowerShell runs (marked real_powershell) need Windows.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import urllib.error
import zipfile
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from basil import config, pairqr
from basil.brain.local_engine import APP_MODEL, FAST_MODEL, LocalEngine
from basil.skills.registry import ToolRegistry
from basil.voice import wakemodel
from tests.test_local_engine import FakeModelServer

ROOT = Path(__file__).resolve().parents[1]
PS_FILES = ["installer/install.ps1", "installer/common.ps1", "installer/launch.ps1", "installer/run-bundled.ps1",
            "installer/uninstall.ps1"]


def text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


def section(script: str, start: str, end: str) -> str:
    return script[script.index(start):script.index(end, script.index(start))]


INSTALL = text("installer/install.ps1")
COMMON = text("installer/common.ps1")
PARTS = ("voice", "mic", "chat", "tailscale", "startup", "phone")
STEPS = {  # each part's own step in install.ps1
    "voice": ("# ---- 2b. Natural voice", "# ---- 2c."),
    "mic": ("# ---- 2c. Hands-free mic", "# ---- 2d."),
    "chat": ("# ---- 2d. Free local chat", "# ---- 2e."),
    "tailscale": ("# ---- 2e. Phone access with Tailscale", "# ---- 3."),
    "startup": ("# ---- 4a. Start at sign-in", "# ---- 4b."),
    "phone": ("# ---- 6. Pair your phone", "if ($DryRun) {\n    Say ''\n    Say 'Dry run finished."),
}


# ------------------------------------------------------------------ every part listed first, each one skippable
def test_every_part_is_listed_with_what_it_is_before_anything_runs():
    assert re.search(r"\$PartOrder = @\('voice', 'mic', 'chat', 'tailscale', 'startup', 'phone'\)", COMMON)
    for part in PARTS:
        assert re.search(rf"^\s+{part}\s+= '", COMMON, re.M), f"{part} has no name"
        assert re.search(rf'^\s+{part}\s+= ["\']', section(COMMON, "$PartWhat = @{", "\n}\n"), re.M), part
    what = section(COMMON, "$PartWhat = @{", "\n}\n")
    for size in ("267 MB", "40 MB", "2.5 GB", "administrator once"):  # downloads say how big; Tailscale says UAC
        assert size in what, size
    overview = INSTALL.index("sets up these parts. Each one is optional")
    for part, (start, _end) in STEPS.items():
        assert INSTALL.index(start) > overview, part


def test_each_step_runs_only_when_its_part_was_kept():
    for part, (start, end) in STEPS.items():
        step = section(INSTALL, start, end)
        assert f"$Want['{part}']" in step, part
        if part != "tailscale":   # the Tailscale step also has -NoTailscale in front: test_installer_tailscale
            first_if = re.search(r"^if \((.*)\) \{$", step, re.M)
            assert first_if and f"$Want['{part}']" in first_if.group(1), part
        assert "Invoke-Change" in step, f"{part}: every change goes through Invoke-Change (shown in a dry run)"
        assert not re.search(r"\bFail\b", step), f"{part}: an optional part never stops the install"


def test_the_question_takes_enter_numbers_or_none_and_yes_never_answers_it():
    ask = section(INSTALL, "# ---- 2a.", "function Show-Part")
    assert "Press Enter to set up: " in ask and "type the numbers of the parts you want" in ask and "all or none" in ask
    # Enter takes only parts with no license to read, no account, no administrator and no open microphone
    assert "$UsualParts = @('chat', 'startup')" in COMMON and "$keep = $Usual" in ask
    assert "$Yes" not in ask   # -Yes only skips "Press Enter to go on"
    # three answers that weren't understood set up nothing, rather than everything
    assert "$keep = @()   # three answers" in ask
    # -Parts names them up front (automated runs, the Sandbox test) and never asks
    assert "[string[]]$Parts = @()" in INSTALL and "elseif ($Parts.Count -gt 0)" in ask
    # what was left out is remembered, so an update doesn't ask again
    assert "Set-SkippedParts $Root $left" in ask


def test_one_enter_is_enough_and_the_window_closes_itself_when_all_went_well():
    ask = section(INSTALL, "# ---- 2a.", "function Show-Part")
    assert "$Asked = $true" in ask and "$Asked)) {\n    [void](Read-Host 'Press Enter to go on" in INSTALL
    assert "Type agree and press Enter" in INSTALL   # the terms keep their own question
    cmd = text("Install Tactwell.cmd")
    assert cmd.index('if "%RC%"=="0" if "%~1"=="" exit /b 0') < cmd.index("\npause")   # a failure still waits
    assert "Not set up yet: " in INSTALL[INSTALL.index("if ($Asked -and -not $Missing)"):]   # so does a missed part


def test_a_dry_run_shows_every_step_and_changes_nothing():
    ask = section(INSTALL, "# ---- 2a.", "function Show-Part")
    assert "Dry run, would ask which parts to keep" in ask
    assert "if (-not $DryRun) {\n    $left" in ask   # nothing remembered either


def test_licenses_are_shown_before_downloads_that_have_terms():
    voice = section(INSTALL, *STEPS["voice"])
    assert "voice-download" in voice and "--yes" not in voice   # Supertonic's own license question stays
    assert "wake-download --yes" in section(INSTALL, *STEPS["mic"])   # Apache 2.0: listed, then fetched
    assert "Apache 2.0" in wakemodel.TERMS


# ------------------------------------------------------------------ the parts themselves
def test_the_mic_is_turned_on_only_once_the_wake_word_model_is_here():
    mic = section(INSTALL, *STEPS["mic"])
    assert mic.index("wake-download") < mic.index("Test-Path -LiteralPath (Join-Path $Root \"voices\\$VoskName\\am\")")
    assert mic.index("voices\\$VoskName\\am") < mic.index("Set-EnvValue $Root 'BASIL_LOCAL_MIC' 'true'")
    assert "the LOCAL_MIC line in .env to false" in mic   # says how to turn it off


def test_mic_models_have_one_name_everywhere():
    build = text("scripts/build_release.py")
    assert config.MIC_DEFAULTS["silero_vad"] == "runtime/mic/silero_vad.onnx"
    assert config.MIC_DEFAULTS["smart_turn"] == "runtime/mic/smart-turn-v3.2-cpu.onnx"
    assert config.MIC_DEFAULTS["wake"] == f"voices/{wakemodel.NAME}"
    assert "$MicModels = @('runtime\\mic\\silero_vad.onnx', 'runtime\\mic\\smart-turn-v3.2-cpu.onnx')" in COMMON
    assert f"$VoskName = '{wakemodel.NAME}'" in COMMON
    assert 'MIC_FILES = ("silero_vad.onnx", "smart-turn-v3.2-cpu.onnx")' in build
    assert 'mic = ["sounddevice>=0.4", "vosk>=0.3"]' in text("pyproject.toml")
    # updates replace runtime\ (the shipped models come along) and never touch voices\ (the downloaded one stays)
    assert "'runtime'" in section(COMMON, "function Get-UpdateItems", "\n}\n")
    assert "if ($first -eq 'data' -or $first -eq 'voices'" in COMMON


def test_config_uses_the_shipped_mic_models_only_when_they_are_there(tmp_path):
    assert config.mic_default("silero_vad", tmp_path) == ""
    (tmp_path / "runtime" / "mic").mkdir(parents=True)
    (tmp_path / "runtime" / "mic" / "silero_vad.onnx").write_bytes(b"x")
    assert config.mic_default("silero_vad", tmp_path) == str(tmp_path / "runtime/mic/silero_vad.onnx")
    s = config.Settings.from_env({"BASIL_SILERO_VAD_MODEL": "mine.onnx"})
    assert s.silero_vad_model == "mine.onnx"   # a setting in .env always wins


def test_local_chat_makes_tactwell_fast_from_its_modelfile():
    chat = section(INSTALL, *STEPS["chat"])
    assert "& $ollama pull $FastBase" in chat
    assert chat.index("pull $FastBase") < chat.index("create $FastModel -f (Join-Path $Root $FastModelfile)")
    assert "$FastBase = 'qwen3:4b-instruct-2507-q4_K_M'" in COMMON
    assert "FROM qwen3:4b-instruct-2507-q4_K_M" in text("config/ollama/tactwell-fast.Modelfile")
    assert "Test-Signed $ollama 'Ollama'" in chat   # the signature before Ollama is ever run


def test_start_at_sign_in_is_a_startup_folder_shortcut_that_opens_no_browser():
    startup = section(INSTALL, *STEPS["startup"])
    assert "$StartupPath = Join-Path ([Environment]::GetFolderPath('Startup')) \"$AppName.lnk\"" in COMMON
    assert "$lnk.Arguments = $startArgs" in startup and "Get-StartupArgs $Launch" in startup
    assert "-AtSignIn'" in section(COMMON, "function Get-StartupArgs", "\n}\n")
    launch = text("installer/launch.ps1")
    assert "[switch]$AtSignIn" in launch and "if ($AtSignIn) { return }" in section(launch, "function Open-App", "\n}\n")
    assert "if ($AtSignIn) { $again += '-AtSignIn' }" in launch   # kept when an update reruns it from %TEMP%
    # someone else's Startup shortcut of the same name is only replaced on a yes
    assert "Type yes to replace it" in startup


def test_uninstall_removes_only_our_own_startup_shortcut():
    un = text("installer/uninstall.ps1")
    block = section(un, "if (Test-Path -LiteralPath $StartupPath)", "# ---- 3.")
    assert "if ($current -eq (Get-StartupArgs $Launch))" in block and "Left the Startup shortcut alone" in block


def test_phone_pairing_is_the_last_step_and_clears_the_code():
    phone = section(INSTALL, *STEPS["phone"])
    assert INSTALL.index("& $Launch -DryRun:$DryRun -FromInstaller") < INSTALL.index(STEPS["phone"][0])
    assert "phone-pair" in phone and "Clear-Host" in phone
    assert phone.index("$pc -eq 0") < phone.index("Clear-Host")
    assert "if ($PhoneAccess -ne 'ready' -and -not $DryRun)" in phone   # needs Tailscale signed in first
    assert "never funnel" in phone and "funnel" not in phone.replace("never funnel", "")


# ------------------------------------------------------------------ after an update from 0.1.4
def test_an_update_offers_the_missing_parts_once_in_its_own_window():
    rb = text("installer/run-bundled.ps1")
    offer = section(rb, "# Once per version", "    & $py -m $LIVE_NAMES.Module doctor")
    assert "if ($version -and $offered -ne $version)" in offer
    assert offer.index("WriteAllText($offeredFile") < offer.index("Start-Process")   # once, even if it fails later
    assert "$skipped -notcontains $_" in offer   # never a part turned down before
    assert "install.ps1') + '\" -Missing -AllowAdmin'" in offer and "-Wait" not in offer   # its own window; the app starts anyway
    assert "} catch {" in offer and "Starting anyway" in offer
    # a fresh install records this version, so its own first start doesn't ask again
    assert "'setup-offered.txt'), (Get-AppVersion $Root)" in INSTALL


def test_missing_mode_asks_no_terms_and_starts_no_second_copy():
    assert "if ($BundledPy -and -not $Missing) {" in INSTALL
    assert "if (-not $BundledPy -and -not $Missing) {" in INSTALL
    assert "if ($Missing -and (Test-TermsMissing $Root))" in INSTALL
    assert "if (-not $Missing) {\nSay ''\nSay 'This will:'" in INSTALL   # no Start menu step or second launch
    start = section(INSTALL, "# ---- 5. Start it", "# ---- 6.")
    assert start.index("if ($Missing)") < start.index("& $Launch")
    assert "Stop-AppProcesses $Root" in start and "Type restart" in start   # a restart only on the user's word


def test_powershell_names_dont_collide():
    """PowerShell names are case-insensitive: $missing would overwrite the -Missing switch."""
    seen: dict[str, set[str]] = {}
    for name in re.findall(r"\$([A-Za-z_]\w*)", INSTALL):
        seen.setdefault(name.lower(), set()).add(name)
    assert seen["missing"] == {"Missing"}
    assert seen.get("parts", {"Parts"}) == {"Parts"}


def test_scripts_stay_ascii_for_windows_powershell():
    for rel in PS_FILES:
        assert (ROOT / rel).read_bytes().isascii(), rel


@pytest.mark.real_powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="needs Windows PowerShell")
def test_set_env_value_changes_one_line(tmp_path):
    (tmp_path / ".env.example").write_text("A=1\nBASIL_LOCAL_MIC=false\nB=2\n", encoding="utf-8")
    fn = section(COMMON, "function Set-EnvValue", "\n}\n") + "\n}\n"
    get = section(COMMON, "function Get-EnvValue", "\n}\n") + "\n}\n"
    script = tmp_path / "t.ps1"
    script.write_text(fn + get + f"Set-EnvValue '{tmp_path}' 'BASIL_LOCAL_MIC' 'true'\n"
                      f"Set-EnvValue '{tmp_path}' 'NEW_ONE' 'x'\nWrite-Host (Get-EnvValue '{tmp_path}' 'BASIL_LOCAL_MIC')\n",
                      encoding="utf-8")
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                          capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "true", done.stdout + done.stderr
    assert (tmp_path / ".env").read_text(encoding="utf-8").splitlines() == ["A=1", "BASIL_LOCAL_MIC=true", "B=2", "NEW_ONE=x"]


# ------------------------------------------------------------------ the app prefers tactwell-fast once it's there
class Inventory(FakeModelServer):
    def __init__(self, ids: list[str]) -> None:
        super().__init__([], ids[0])
        self.ids = ids

    async def models(self, request: web.Request) -> web.Response:
        return web.json_response({"data": [{"id": i} for i in self.ids]})


async def test_nobody_chose_a_model_so_tactwell_fast_is_used(bus) -> None:  # type: ignore[no-untyped-def]
    async with Inventory(["tactwell:latest", "tactwell-fast:latest"]) as fake:
        eng = LocalEngine(bus, ToolRegistry(), fake.url, APP_MODEL, lambda: "S")
        eng.prefer_fast = True
        assert await eng.ready() and eng.model == FAST_MODEL


async def test_without_tactwell_fast_the_old_copy_still_works(bus) -> None:  # type: ignore[no-untyped-def]
    async with Inventory(["tactwell:latest"]) as fake:
        eng = LocalEngine(bus, ToolRegistry(), fake.url, APP_MODEL, lambda: "S")
        eng.prefer_fast = True
        assert await eng.ready() and eng.model == APP_MODEL


async def test_a_model_chosen_on_systems_stays_chosen(bus) -> None:  # type: ignore[no-untyped-def]
    async with Inventory(["tactwell:latest", "tactwell-fast:latest"]) as fake:
        eng = LocalEngine(bus, ToolRegistry(), fake.url, APP_MODEL, lambda: "S")
        eng.prefer_fast = True
        eng.use(APP_MODEL)   # the user picked the old one on Systems
        assert await eng.ready() and eng.model == APP_MODEL


def test_only_a_missing_setting_lets_the_app_prefer_it():
    assert config.Settings.from_env({}).local_llm_model_defaulted
    assert not config.Settings.from_env({"BASIL_LOCAL_LLM_MODEL": "tactwell"}).local_llm_model_defaulted
    assert not config.Settings().local_llm_model_defaulted
    app = text("basil/app.py")
    assert 'elif self.local_mind is not None and getattr(settings, "local_llm_model_defaulted", False):' in app


# ------------------------------------------------------------------ the QR code at the end
def test_console_qr_draws_the_codes_modules():
    import qrcode

    out = pairqr.console_qr("https://pc.example.ts.net/?token=bdk_abc")
    assert set(out) <= {"█", "▀", "▄", " ", "\n"}
    qr = qrcode.QRCode(border=4, error_correction=qrcode.constants.ERROR_CORRECT_L)
    qr.add_data("https://pc.example.ts.net/?token=bdk_abc")
    qr.make(fit=True)
    rows = qr.get_matrix()
    lines = out.split("\n")
    assert len(lines) == (len(rows) + 1) // 2 and all(len(line) == len(rows[0]) for line in lines)
    for y, row in enumerate(rows):   # light modules are drawn, dark ones left as the console's background
        for x, dark in enumerate(row):
            ch = lines[y // 2][x]
            top = ch in "█▀"
            bottom = ch in "█▄"
            assert (top if y % 2 == 0 else bottom) == (not dark)


@pytest.mark.parametrize("answer,code,says", [
    ({"state": "ready", "https_url": "https://pc.ts.net", "phone_url": "https://pc.ts.net/?token=bdk_x"}, 0, "pc.ts.net"),
    ({"state": "signin", "detail": "NeedsLogin"}, 2, "Log in"),
    ({"state": "install", "link": "https://tailscale.com/download"}, 2, "isn't installed"),
    ({"state": "https", "step": "turn on HTTPS", "link": "https://login.tailscale.com/admin/dns"}, 2, "turn on HTTPS"),
    ({"state": "error", "detail": "serve failed"}, 1, "serve failed"),
])
def test_pair_says_what_the_app_answered(answer, code, says):
    got, lines, link = pairqr.pair(8765, post=lambda url: answer)
    assert got == code and any(says in line for line in lines)
    assert link == (answer.get("phone_url") or "")


def test_pair_only_talks_to_this_pc():
    asked: list[str] = []
    pairqr.pair(8765, post=lambda url: asked.append(url) or {})
    assert asked == ["http://127.0.0.1:8765/api/phone/connect"]


def test_pair_when_the_app_refuses_or_is_down():
    def refuse(url):  # type: ignore[no-untyped-def]
        raise urllib.error.HTTPError(url, 403, "no", {}, None)  # type: ignore[arg-type]

    def down(url):  # type: ignore[no-untyped-def]
        raise ConnectionRefusedError()

    assert pairqr.pair(1, post=refuse)[0] == pairqr.FAILED
    assert pairqr.pair(1, post=down)[0] == pairqr.FAILED


def test_the_phones_link_is_drawn_never_printed(monkeypatch, capsys):
    from basil.__main__ import main

    monkeypatch.setattr(pairqr, "_post", lambda url: {"state": "ready", "https_url": "https://pc.ts.net",
                                                      "phone_url": "https://pc.ts.net/?token=bdk_secretkey"})
    monkeypatch.setattr(pairqr.pair, "__defaults__", (pairqr._post,))
    assert main(["phone-pair"]) == 0
    out = capsys.readouterr().out
    assert "bdk_secretkey" not in out and "█" in out and "Don't share this code" in out


# ------------------------------------------------------------------ the wake-word model download
def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


class Reply(io.BytesIO):
    def __enter__(self):  # type: ignore[no-untyped-def]
        return self

    def __exit__(self, *a: Any) -> None:
        self.close()


def _pin(monkeypatch, data: bytes) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(wakemodel, "SIZE", len(data))
    monkeypatch.setattr(wakemodel, "SHA256", hashlib.sha256(data).hexdigest())


def test_wake_model_downloads_checks_and_unpacks(tmp_path, monkeypatch):
    data = _zip({f"{wakemodel.NAME}/am/final.mdl": b"m", f"{wakemodel.NAME}/conf/model.conf": b"c"})
    _pin(monkeypatch, data)
    asked: list[str] = []
    where = wakemodel.download(tmp_path, opener=lambda req, timeout: asked.append(req.full_url) or Reply(data))
    assert where == tmp_path / wakemodel.NAME and wakemodel.ready(tmp_path)
    assert asked == [wakemodel.URL] and wakemodel.URL.startswith("https://alphacephei.com/")
    assert (where / "am" / "final.mdl").read_bytes() == b"m"
    assert sorted(p.name for p in tmp_path.iterdir()) == [wakemodel.NAME]   # no .part or staging left
    wakemodel.download(tmp_path, opener=lambda *a, **k: pytest.fail("already here: nothing is fetched"))


@pytest.mark.parametrize("files", [{"other/am/x": b"1"}, {f"{wakemodel.NAME}/../evil": b"1"},
                                   {f"{wakemodel.NAME}/conf/x": b"1"}])
def test_a_zip_that_isnt_the_model_leaves_nothing(tmp_path, monkeypatch, files):
    data = _zip(files)
    _pin(monkeypatch, data)
    with pytest.raises(RuntimeError):
        wakemodel.download(tmp_path, opener=lambda req, timeout: Reply(data))
    assert list(tmp_path.iterdir()) == []


def test_a_download_that_doesnt_match_its_checksum_is_thrown_away(tmp_path, monkeypatch):
    data = _zip({f"{wakemodel.NAME}/am/final.mdl": b"m"})
    _pin(monkeypatch, data)
    with pytest.raises(RuntimeError, match="thrown away"):
        wakemodel.download(tmp_path, opener=lambda req, timeout: Reply(data[:-1] + b"X"))
    assert list(tmp_path.iterdir()) == []


def test_the_release_pins_the_wake_model():
    assert len(wakemodel.SHA256) == 64 and 30_000_000 < wakemodel.SIZE < 60_000_000


# ------------------------------------------------------------------ the zip ships the mic
def _build_release():  # type: ignore[no-untyped-def]
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import build_release
    finally:
        sys.path.pop(0)
    return build_release


def test_the_mic_wheels_and_models_go_in_with_the_speech_model(tmp_path, monkeypatch):
    br = _build_release()
    (tmp_path / "pyproject.toml").write_text(text("pyproject.toml"), encoding="utf-8")
    assert "sounddevice>=0.4" in br.core_requirements(str(tmp_path), [br.STT_EXTRA, br.MIC_EXTRA])
    assert "sounddevice>=0.4" not in br.core_requirements(str(tmp_path), br.STT_EXTRA)
    mic = tmp_path / "mic"
    mic.mkdir()
    (mic / "silero_vad.onnx").write_bytes(b"s")
    (mic / "LICENSE").write_text("MIT and BSD-2-Clause\n", encoding="utf-8")
    pins = {"silero_vad.onnx": hashlib.sha256(b"s").hexdigest()}
    (mic / "MODEL.json").write_text(json.dumps({"name": "Silero VAD + Smart Turn", "source": "s", "revision": "r",
                                                "license": "MIT, BSD-2-Clause", "sha256": pins}), encoding="utf-8")
    monkeypatch.setattr(br, "check_python_zip", lambda *a: None)
    with pytest.raises(br.BuildError, match="--stt-model too"):
        br.build("app", "py.zip", "0" * 64, "wheels", "inst", str(tmp_path / "o.zip"), mic=str(mic))
    real = br.stt_model
    monkeypatch.setattr(br, "stt_model", lambda path, *a: real(path, *a) if path == str(mic) else {})
    with pytest.raises(br.BuildError, match="smart-turn-v3.2-cpu.onnx"):
        br.build("app", "py.zip", "0" * 64, "wheels", "inst", str(tmp_path / "o.zip"), stt="x", mic=str(mic))


def test_no_variable_is_followed_by_a_colon():
    """Windows PowerShell 5.1 reads "$AppName:" as a drive-qualified name and the whole script fails to parse
    (found in the Sandbox run): write ${AppName}: instead."""
    scopes = ("script", "env", "global", "local", "using", "private")
    for rel in PS_FILES:
        for m in re.finditer(r"\$([A-Za-z_]\w*):(?!:)", text(rel)):
            assert m.group(1).lower() in scopes, f"{rel}: ${m.group(1)}:"


def test_the_update_offer_opens_even_for_an_admin_account():
    # UAC off runs everything elevated; Install's first-install admin refusal would close the offer unseen
    assert "-Missing -AllowAdmin'" in text("installer/run-bundled.ps1")


@pytest.mark.real_powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="needs Windows PowerShell")
def test_an_account_that_is_always_administrator_can_install(tmp_path):
    # 0.2.3 told it to double-click "normally", which is what it had done: there was no way in
    fn = section(COMMON, "function Test-AlwaysAdmin", "\n}\n") + "\n}\n"
    me, builtin = "S-1-5-21-1-2-3-1001", "S-1-5-21-1-2-3-500"
    script = tmp_path / "t.ps1"
    guard = section(INSTALL, "$me = New-Object", "$absent")
    read = guard[guard.index("$uac = "):guard.index("if (-not (Test-AlwaysAdmin")]  # as install.ps1 reads this PC
    script.write_text("Set-StrictMode -Version 2.0; $ErrorActionPreference = 'Stop'\n" + fn + read + f"""
$null = Test-AlwaysAdmin '{me}' $uac.EnableLUA $uac.FilterAdministratorToken
Test-AlwaysAdmin '{me}' 1 $null
Test-AlwaysAdmin '{me}' $null $null
Test-AlwaysAdmin '{me}' 0 $null
Test-AlwaysAdmin '{builtin}' 1 $null
Test-AlwaysAdmin '{builtin}' 1 1
""", encoding="utf-8")
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                          capture_output=True, text=True, timeout=60)
    assert done.stdout.split() == ["False", "False", "True", "True", "False"], done.stdout + done.stderr
    assert guard.index("Test-AlwaysAdmin $me") < guard.index("not with Run as administrator")


def test_downloads_use_the_ca_list_that_came_in_the_zip():
    # a new PC's Windows root store fills in on demand, so the bundled Python couldn't verify the download sites
    ask = section(INSTALL, "# ---- 2a.", "function Show-Part")
    assert "certifi\\cacert.pem" in ask and "if (-not $env:SSL_CERT_FILE -and" in ask
    assert ask.index("SSL_CERT_FILE") < INSTALL.index("voice-download")


def test_vosk_ships_its_license_text():
    assert "Apache License" in text("LICENSES/packages/vosk/LICENSE")


def test_a_wheel_that_says_unknown_has_no_license_until_checked_by_hand():
    br = _build_release()
    meta = {"License": "UNKNOWN", "classifiers": []}
    assert br.license_of(meta) == ""   # so the build stops on it instead of shipping "UNKNOWN"
    assert br.license_of(meta, "vosk") == "Apache-2.0"
    assert (ROOT / "LICENSES" / "packages" / "vosk" / "LICENSE").is_file()


async def test_ready_right_after_the_pc_boots(bus, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """time.monotonic() counts from boot: started at sign-in, it can be under 60 s, which the never-checked health
    (0.0) used to read as "checked just now, not ready" for the first minute. Found in a freshly started container."""
    import time as _time

    async with Inventory(["tactwell-fast:latest"]) as fake:
        monkeypatch.setattr(_time, "monotonic", lambda: 12.0)
        eng = LocalEngine(bus, ToolRegistry(), fake.url, FAST_MODEL, lambda: "S")
        assert await eng.ready()


@pytest.mark.real_powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="needs Windows PowerShell")
def test_an_install_inside_downloads_says_what_emptying_it_would_delete(tmp_path):
    note = section(INSTALL, "# where Explorer's Extract All puts it", "if ($Root.Length -gt 150)")
    script = tmp_path / "t.ps1"
    script.write_text("function Say([string]$Text) { $script:said++ }\n$AppName = 'Tactwell'\n"
                      "foreach ($Root in 'C:\\Users\\a\\Downloads\\zip\\tactwell', 'C:\\Users\\a\\Downloads', "
                      "'C:\\Users\\a\\Tactwell', 'C:\\Users\\a\\My Downloads kept\\t') {\n$said = 0\n" + note + "\n$said }\n",
                      encoding="utf-8")
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                          capture_output=True, text=True, timeout=60)
    assert done.stdout.split() == ["1", "1", "0", "0"], done.stdout + done.stderr
