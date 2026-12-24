"""Versioned settings with step-by-step migrations. Standard library only.

    python settings_migrate.py settings.json              # bring it up to the newest version
    python settings_migrate.py settings.json --dry-run    # show what would change, write nothing
    python settings_migrate.py settings.json --to 3       # stop at version 3

Rules:
  * A backup is written first (settings.json.v1.bak, never overwriting an older backup) and read back to
    check it matches, before anything else happens.
  * Each step moves exactly one version up. Keys a step doesn't know are kept, at every level.
  * A bad file (not JSON, not an object, a version that isn't a whole number, or newer than this app knows)
    is left untouched, with no backup, and a plain error comes back.
  * If any step fails, the file is left as it was (the backup stays too) and the error names the step.
  * The new file is written to a temporary file next to it and swapped in, so a crash can't leave half a file.
A file with no "version" is treated as version 1 (the first settings files had none).
"""
import argparse
import copy
import json
import os
import sys
import tempfile

CURRENT = 4
ACT_ROWS = ("timer", "scene", "light", "plug", "climate", "media", "reminder")  # as in permissions/policy.py


class MigrationError(Exception):
    """A plain sentence for the user. The settings file was not changed."""


# ---- the steps. Each takes a copy of version N and returns version N+1. ----

def v1_to_v2(s):
    """One wake word becomes a list of wake words."""
    if "wake_word" in s:
        w = s.pop("wake_word")
        if not isinstance(w, str) or not w.strip():
            raise ValueError("wake_word should be text")
        s.setdefault("wake_words", [w.strip()])
    else:
        s.setdefault("wake_words", ["hey basil"])
    return s


def v2_to_v3(s):
    """Speech speed as a percent (150) becomes a rate (1.5), inside a "voice" section."""
    voice = s.get("voice")
    if isinstance(voice, str):
        voice = {"name": voice}
    elif voice is None:
        voice = {}
    elif not isinstance(voice, dict):
        raise ValueError("voice should be a name or a section")
    if "speech_speed" in s:
        pct = s.pop("speech_speed")
        if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not 25 <= pct <= 400:
            raise ValueError("speech_speed should be a percent from 25 to 400")
        voice.setdefault("rate", round(pct / 100.0, 2))
    voice.setdefault("rate", 1.0)
    s["voice"] = voice
    return s


def v3_to_v4(s):
    """The old "confirm_timers" switch moves into a "permissions" section shaped like permissions/policy.py's settings.
    New files start on the minimal profile; an old "ask me before timers" choice is kept."""
    perms = s.get("permissions") if isinstance(s.get("permissions"), dict) else {}
    perms.setdefault("profile", "minimal")
    acts = perms.get("act_without_asking") if isinstance(perms.get("act_without_asking"), dict) else {}
    for k in ACT_ROWS:
        acts.setdefault(k, True)
    if "confirm_timers" in s:
        old = s.pop("confirm_timers")
        if not isinstance(old, bool):
            raise ValueError("confirm_timers should be true or false")
        if old:
            acts["timer"] = False
            perms["profile"] = "custom"
    perms["act_without_asking"] = acts
    for k in ("confirm_messages_and_calls", "confirm_money", "confirm_after_reading_outside_text",
              "block_locks", "block_garage", "block_alarm", "block_cameras"):
        perms.setdefault(k, True)
    s["permissions"] = perms
    return s


STEPS = {1: v1_to_v2, 2: v2_to_v3, 3: v3_to_v4}


# ---- reading and writing ----

def read(path):
    """-> (raw bytes, settings dict, version). Raises MigrationError for a bad file."""
    name = os.path.basename(path)
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        raise MigrationError("%s wasn't found." % name)
    except OSError as e:
        raise MigrationError("%s couldn't be opened (%s)." % (name, e.strerror or type(e).__name__))
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except UnicodeDecodeError:
        raise MigrationError("%s isn't readable text, so it was left as it is." % name)
    except ValueError as e:
        raise MigrationError("%s isn't valid settings (line %s), so it was left as it is."
                             % (name, getattr(e, "lineno", "?")))
    if not isinstance(data, dict):
        raise MigrationError("%s doesn't hold a settings section, so it was left as it is." % name)
    version = data.get("version", 1)
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise MigrationError("%s has a version that isn't a whole number from 1 up, so it was left as it is."
                             % name)
    if version > CURRENT:
        raise MigrationError("%s is from a newer Basil (version %d; this one knows up to %d), so it was left "
                             "as it is." % (name, version, CURRENT))
    return raw, data, version


def plan(data, version, target=CURRENT):
    """Run the steps on a copy. -> (new settings, [(from, to, step doc)]). Raises MigrationError."""
    if not 1 <= target <= CURRENT:
        raise MigrationError("There is no settings version %s." % target)
    if target < version:
        raise MigrationError("Settings can't be moved back from version %d to %d." % (version, target))
    s = copy.deepcopy(data)
    done = []
    for v in range(version, target):
        try:
            s = STEPS[v](s)
        except (ValueError, TypeError, KeyError) as e:
            raise MigrationError("Updating settings from version %d to %d stopped: %s. Nothing was changed."
                                 % (v, v + 1, e))
        s["version"] = v + 1
        done.append((v, v + 1, (STEPS[v].__doc__ or "").strip().splitlines()[0]))
    return s, done


def _backup_path(path, version):
    base = "%s.v%d.bak" % (path, version)
    if not os.path.exists(base):
        return base
    n = 2
    while os.path.exists("%s.%d" % (base, n)):
        n += 1
    return "%s.%d" % (base, n)


def _write_new(path, data, fname_hint):
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".%s." % fname_hint, suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def migrate_file(path, target=CURRENT, dry_run=False):
    """-> dict(from, to, steps, backup, changed). Raises MigrationError; the file is then unchanged."""
    raw, data, version = read(path)
    new, done = plan(data, version, target)
    result = {"from": version, "to": new.get("version", version), "steps": done, "backup": None,
              "changed": bool(done)}
    if not done or dry_run:
        return result
    backup = _backup_path(path, version)
    try:
        with open(backup, "xb") as f:
            f.write(raw)
        with open(backup, "rb") as f:
            if f.read() != raw:
                raise OSError("the backup didn't read back the same")
    except OSError as e:
        raise MigrationError("A backup couldn't be made (%s), so the settings were left as they are."
                             % (e.strerror or e))
    result["backup"] = backup
    try:
        _write_new(path, new, os.path.basename(path))
    except OSError as e:
        raise MigrationError("The updated settings couldn't be saved (%s). The old file is unchanged and a "
                             "backup is at %s." % (e.strerror or e, os.path.basename(backup)))
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("settings")
    p.add_argument("--to", type=int, default=CURRENT)
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    try:
        r = migrate_file(a.settings, a.to, a.dry_run)
    except MigrationError as e:
        print(str(e))
        return 1
    if not r["changed"]:
        print("Settings are already at version %d. Nothing to do." % r["from"])
        return 0
    for v, w, doc in r["steps"]:
        print("version %d to %d: %s" % (v, w, doc))
    if a.dry_run:
        print("Dry run: nothing was written.")
    else:
        print("Done. Backup: %s" % os.path.basename(r["backup"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
