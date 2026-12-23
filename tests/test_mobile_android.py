"""The Android app's own rules, without a phone: when it listens, what counts as its name, and what never leaves it."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "mobile" / "android"
JAVA = APP / "app" / "src" / "main" / "java" / "app" / "tactwell"
MANIFEST = (APP / "app" / "src" / "main" / "AndroidManifest.xml").read_text(encoding="utf-8")


def _java(name: str) -> str | None:
    home = os.environ.get("JAVA_HOME", "")
    return shutil.which(name, path=str(Path(home) / "bin")) if home else shutil.which(name)


def test_the_listening_rules(tmp_path: Path) -> None:
    javac, java = _java("javac"), _java("java")
    if not javac or not java:
        pytest.skip("needs a JDK (JAVA_HOME)")
    files = [str(JAVA / f"{n}.java") for n in ("Gate", "Words", "Rules", "Ear")] + [str(APP / "checks" / "EarCheck.java")]
    subprocess.run([javac, "-Xlint:all", "-Werror", "-d", str(tmp_path), *files], check=True, timeout=120)
    done = subprocess.run([java, "-cp", str(tmp_path), "app.tactwell.EarCheck"], capture_output=True, text=True, timeout=120)
    assert done.stdout.strip() == "ok", done.stderr


def test_a_link_that_fails_keeps_the_old_pc_and_its_name(tmp_path: Path) -> None:
    javac, java = _java("javac"), _java("java")
    if not javac or not java:
        pytest.skip("needs a JDK (JAVA_HOME)")
    files = [str(p) for p in (APP / "checks" / "stubs").rglob("*.java")]
    files += [str(JAVA / "Prefs.java"), str(JAVA / "Rules.java"), str(APP / "checks" / "PrefsCheck.java")]
    subprocess.run([javac, "-Xlint:all", "-Werror", "-d", str(tmp_path), *files], check=True, timeout=120)
    done = subprocess.run([java, "-cp", str(tmp_path), "app.tactwell.PrefsCheck"], capture_output=True, text=True, timeout=120)
    assert done.stdout.strip() == "ok", done.stderr
    main = (JAVA / "MainActivity.java").read_text(encoding="utf-8")
    connect = main[main.index("private void connect("):main.index("private void welcome(")]
    # the screen uses exactly what the check above proves, and never writes the old pair back by hand (that dropped the name)
    assert "Prefs.pairing(this)" in connect and "Prefs.pairing(this, was)" in connect and connect.count("Prefs.pair(") == 1


def test_stop_ends_an_answer_at_once() -> None:
    ear = (JAVA / "EarService.java").read_text(encoding="utf-8")
    gone = ear[ear.index("public void onDestroy()"):ear.index("private void poke()")]
    assert "talking.stop()" in gone and "asked::stop" in gone  # the voice, and the wait for the PC
    answer = ear[ear.index("private void answer("):ear.index("private void openMic()")]
    assert answer.count("if (!running) return;") == 2 and "this.call = new Call()" in answer
    pc = (JAVA / "Pc.java").read_text(encoding="utf-8")
    assert "call.on(http)" in pc and "!call.stopped() && (line = lines.readLine())" in pc
    speaker = (JAVA / "Speaker.java").read_text(encoding="utf-8")
    stop = speaker[speaker.index("void stop()"):speaker.index("private void run()")]
    assert "waiting.clear()" in stop and "thread.interrupt()" in stop  # finish() would wait up to two minutes


def test_the_app_outlives_its_page() -> None:
    main = (JAVA / "MainActivity.java").read_text(encoding="utf-8")
    gone = main[main.index("public boolean onRenderProcessGone("):main.index("public void onPageStarted(")]
    # false (or no handler) lets Android end the whole app, and listening with it; the dead view must go, a new one comes
    assert "return false" not in gone and gone.count("return true;") == 2
    assert "v.destroy()" in gone and "web = page()" in gone and "all.removeView(v)" in gone
    assert "twice" in gone  # a page that ends its process every time isn't loaded in a loop


def test_the_microphone_follows_androids_rules() -> None:
    assert 'android:foregroundServiceType="microphone"' in MANIFEST
    assert "FOREGROUND_SERVICE_MICROPHONE" in MANIFEST
    restart = (JAVA / "AfterRestart.java").read_text(encoding="utf-8")
    assert "startForegroundService" not in restart and "EarService.again(c)" in restart  # only offers the tap
    ear = (JAVA / "EarService.java").read_text(encoding="utf-8")
    assert "START_STICKY" not in ear and "Stop listening" in ear
    assert ear.count("newWakeLock") == 1 and "lock.acquire(150_000)" in ear  # while answering, never while listening


def test_the_key_only_goes_to_the_paired_pc() -> None:
    assert 'android:usesCleartextTraffic="false"' in MANIFEST and 'android:allowBackup="false"' in MANIFEST
    pc = (JAVA / "Pc.java").read_text(encoding="utf-8")
    assert "setInstanceFollowRedirects(false)" in pc
    assert '"/api/voice/phone/stream?wake=" + how' in pc  # the PC checks the words again before it answers
    assert '"https".equals(u.getScheme())' in (JAVA / "Prefs.java").read_text(encoding="utf-8")
    main = (JAVA / "MainActivity.java").read_text(encoding="utf-8")
    assert "setPositiveButton(\"Connect\"" in main  # a pairing link never connects by itself


def test_it_asks_for_nothing_else() -> None:
    asked = set(re.findall(r'uses-permission android:name="android\.permission\.(\w+)"', MANIFEST))
    assert asked == {"INTERNET", "ACCESS_NETWORK_STATE", "RECORD_AUDIO", "MODIFY_AUDIO_SETTINGS", "FOREGROUND_SERVICE",
                     "FOREGROUND_SERVICE_MICROPHONE", "POST_NOTIFICATIONS", "VIBRATE", "WAKE_LOCK", "RECEIVE_BOOT_COMPLETED"}


def test_no_keys_and_no_internal_names_in_the_project() -> None:
    kept = [p for p in APP.parent.rglob("*") if p.is_file() and not {"build", ".gradle", "model-en-us"} & set(p.parts)]
    assert kept and not [p for p in kept if p.suffix in (".jks", ".keystore", ".p12", ".mobileprovision")]
    for p in kept:
        if p.suffix != ".png":
            text = p.read_text(encoding="utf-8").replace("X-Basil-Token", "").replace("basil/", "").replace('"basil"', "")
            assert not re.search(r"basil|claude|anthropic", text, re.I), p
