"""Which hardware tier this PC is, for picking local models (brain/model_router.py). Read-only.

From Claude Duet's tier detector (package D14-2): ``classify`` reads the text of two read-only Windows
queries (and nvidia-smi when it exists); ``detect`` runs them. One fix: "Intel(R) Graphics" (Core Ultra
integrated graphics) counts as integrated, not as a graphics card.

    python -m basil.brain.hwtier      -> one JSON line: tier, reason, and the model to offer (for the installer)

Tiers: 1 = 8 GB, no usable GPU; 2 = 16 GB, no usable GPU; 3 = 16 GB or more with an 8 GB or larger
graphics card; 4 = 64 GB or more of unified memory (AMD Ryzen AI Max class, or an Apple silicon Mac).

On a Mac there is no PowerShell: ``detect`` reads sysctl (hw.memsize, machdep.cpu.brand_string) instead.
"""
import json
import re
import shutil
import subprocess
import sys

GIB = 1024 ** 3
UINT32_CAP = 4 * GIB - 1           # Win32_VideoController.AdapterRAM is 32-bit: 4 GB or more reads as about 4 GB
INTEGRATED = re.compile(r"intel\(r\) (uhd|hd|iris)|intel\(r\) graphics$|intel (uhd|hd|iris|arc\(tm\) graphics$)|^amd radeon\(tm\) graphics$|"
                        r"^amd radeon graphics$|radeon\(tm\) vega|radeon vega|microsoft basic display|"
                        r"radeon\(tm\) \d{3}m|radeon \d{3}m|parsec|virtual|remote display|citrix", re.I)
UNIFIED = re.compile(r"radeon\(tm\) 80[4-6]0s|radeon 80[4-6]0s|^apple m\d", re.I)


class TierError(ValueError):
    pass


def _records(text):
    """Format-List blocks or ConvertTo-Json output -> list of dicts."""
    text = (text or "").lstrip("﻿").strip()
    if not text:
        return []
    if text[0] in "[{":
        try:
            data = json.loads(text)
        except ValueError:
            raise TierError("could not read the JSON output")
        return data if isinstance(data, list) else [data]
    recs, cur, last = [], {}, None
    for line in text.splitlines():
        if not line.strip():
            if cur:
                recs.append(cur)
                cur, last = {}, None
            continue
        m = re.match(r"^(\w+)\s*:\s?(.*)$", line)
        if m:
            last = m.group(1)
            cur[last] = m.group(2).strip()
        elif last and line.startswith(" "):
            cur[last] += " " + line.strip()          # long values wrap onto the next line
    if cur:
        recs.append(cur)
    return recs


def _int(v):
    if v is None or v == "":
        return None
    try:
        return int(str(v).strip())
    except ValueError:
        return None


def parse_ram(system_text):
    for r in _records(system_text):
        n = _int(r.get("TotalPhysicalMemory"))
        if n:
            return n
    raise TierError("TotalPhysicalMemory not found in the system output")


def parse_video(video_text):
    gpus = []
    for r in _records(video_text):
        name = (r.get("Name") or "").strip()
        if not name:
            continue
        ram = _int(r.get("AdapterRAM"))
        if ram is not None and ram < 0:
            ram += 2 ** 32
        gpus.append({"name": name, "bytes": ram, "source": "cim"})
    return gpus


def parse_nvidia(text):
    out = []
    for line in (text or "").splitlines():
        m = re.match(r"^\s*(.+?),\s*(\d+)\s*MiB\s*$", line)
        if m:
            out.append({"name": m.group(1).strip(), "bytes": int(m.group(2)) * 1024 * 1024, "source": "nvidia-smi"})
    return out


def classify(system_text, video_text, nvidia_text=None):
    ram = parse_ram(system_text)
    ram_gb = ram / GIB
    notes = []
    gpus = parse_video(video_text)
    nv = parse_nvidia(nvidia_text)
    for g in gpus:                                   # nvidia-smi knows the real VRAM
        for n in nv:
            if n["name"].lower() in g["name"].lower() or g["name"].lower() in n["name"].lower():
                g["bytes"], g["source"] = n["bytes"], "nvidia-smi"
    for n in nv:
        if not any(g["source"] == "nvidia-smi" and g["bytes"] == n["bytes"] and n["name"].lower() in g["name"].lower()
                   for g in gpus):
            if not any(n["name"].lower() in g["name"].lower() for g in gpus):
                gpus.append(n)
    unified = [g for g in gpus if UNIFIED.search(g["name"])]
    discrete = [g for g in gpus if not INTEGRATED.search(g["name"]) and not UNIFIED.search(g["name"])]
    best, best_gb = None, 0.0
    for g in discrete:
        b = g["bytes"]
        if b is None:
            notes.append("%s: memory size not reported" % g["name"])
            continue
        if g["source"] == "cim" and b >= UINT32_CAP - 64 * 1024 * 1024:
            notes.append("%s: Windows reports 4 GB, which is its cap; real size unknown without nvidia-smi"
                         % g["name"])
            continue
        if b / GIB > best_gb:
            best, best_gb = g, b / GIB
    if len(discrete) > 1 and best:
        notes.append("%d graphics cards; using the one with the most memory" % len(discrete))
    ram_word = "%d GB" % round(ram_gb)
    if unified and ram_gb >= 56:
        tier, reason = 4, "%s of memory shared with %s" % (ram_word, unified[0]["name"])
    elif best and best_gb >= 7.5 and ram_gb >= 14:
        tier, reason = 3, "%s RAM and %s with %d GB" % (ram_word, best["name"], round(best_gb))
        if best_gb > 12.5 or ram_gb > 34:
            notes.append("more than tier 3 needs; tier 3 is the highest for a separate graphics card")
    elif ram_gb >= 14:
        tier = 2
        reason = "%s RAM, no graphics card with 8 GB or more" % ram_word
        if best and best_gb < 7.5:
            reason += " (%s has %d GB)" % (best["name"], round(best_gb))
    else:
        tier = 1
        reason = "%s RAM" % ram_word
        if best and best_gb >= 7.5:
            notes.append("graphics card is big enough, but RAM under 16 GB keeps this at tier 1")
        if ram_gb < 7:
            notes.append("under 8 GB: below the minimum, local models may not run")
    return {"tier": tier, "reason": reason, "ram_gb": round(ram_gb, 1),
            "gpu": best["name"] if best else (unified[0]["name"] if unified else None),
            "vram_gb": round(best_gb, 1) if best else None, "notes": notes}


def _run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=20,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def mac_queries(run=None):
    """A Mac's answers in the shape classify reads: (system, video). An Apple silicon chip shares its memory with
    its graphics (unified); an Intel Mac's integrated graphics adds nothing, so only its RAM counts."""
    run = run or _run
    ram = _int(run(["sysctl", "-n", "hw.memsize"]))
    chip = (run(["sysctl", "-n", "machdep.cpu.brand_string"]) or "").strip()
    system = json.dumps({"TotalPhysicalMemory": ram}) if ram else ""
    video = json.dumps([{"Name": chip, "AdapterRAM": None}]) if UNIFIED.search(chip) else ""
    return system, video


def detect():
    """This PC's tier from read-only queries; tier 1 (the safest) with a note when they can't be read."""
    if sys.platform == "darwin":
        system, video = mac_queries()
        nvidia = None
    else:
        ps = ["powershell", "-NoProfile", "-NonInteractive", "-Command"]
        system = _run(ps + ["Get-CimInstance Win32_ComputerSystem | Select-Object TotalPhysicalMemory | ConvertTo-Json"])
        video = _run(ps + ["Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM | ConvertTo-Json"])
        nvidia = (_run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"])
                  if shutil.which("nvidia-smi") else None)
    try:
        return classify(system, video, nvidia)
    except TierError as e:
        return {"tier": 1, "reason": "could not read this PC's memory (%s)" % e, "ram_gb": None, "gpu": None,
                "vram_gb": None, "notes": []}


def main(argv=None):
    from .model_router import recommend

    hw = detect()
    print(json.dumps({**hw, "recommend": recommend(hw)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
