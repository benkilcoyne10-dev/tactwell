"""Garlic's security watch: a sweep of Basil and this PC in plain code, with no model call and no cost.

It only looks. It never changes a setting, stops a process, edits a file or touches the house. It checks:

* exposure: Basil, Ollama (the local brain) and the HUD's dev servers listening on this PC only, not on
  whatever Wi-Fi the laptop is sitting on (home, mom's, an airport's)
* the phone path: Tailscale serves Basil to the user's own devices (tailnet only), never Funnel (the internet)
* the API token: set and long (never printed or logged), and when the old ?token= links stop working
* knocks: requests that came with a wrong or missing token in the last day
* Windows: Defender on with fresh definitions, the firewall on for every network type, UAC on, Remote
  Desktop off or reachable from the user's tailnet only (with NLA), Smart App Control still on, the last Windows
  update not too old
* the admin helper (pcadmin.py): every admin change in its audit log was one Basil sent after the user's yes, nobody
  but administrators can change its script, folders or task, and it's the copy setup installed
* back to the desk screen after Remote Desktop (the helper's console-return job): its two tasks are the ones setup
  made, it never moved the user's session more often than its own limit, and it hasn't switched itself off
* startup items: anything new set to run at sign-in since the last sweep (how most malware stays put)
* secrets: an API key, or Basil's own token, pasted into his code, docs or HUD (file and line, never the value)
* the gate: every mapped lock and the garage still waits for the user's yes
* the logs: the gate log's and action log's hash chains still add up (basil/chainlog.py)
* dependencies, weekly: Basil's Python packages and the HUD's npm packages against the OSV vulnerability
  database (only package names and versions leave this PC)

Each check comes back ok, info, warn, bad or unknown. A finding is a warn or a bad, and it's new when it
wasn't in the last sweep. Garlic (the staff's security chief) writes a report only when something is new.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import re
import subprocess
import sys
import time
from collections import Counter, deque
from datetime import date, datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from .. import chainlog

log = logging.getLogger(__name__)

STATE_KEY = "securitywatch.state"
DEPS_EVERY_S = 7 * 86400  # packages against the vulnerability database: weekly
MIN_GAP_S = 300.0  # a sweep asked for within five minutes of the last one gets the last one
KNOCKS_WARN = 20  # wrong-token requests in a day before it's a finding
UPDATE_WARN_DAYS = 45
SIGNATURE_WARN_DAYS = 7
OSV_BATCH = "https://api.osv.dev/v1/querybatch"
UA = "BasilSecurityWatch/1.0 (personal assistant; package names and versions only)"
TAILSCALE = Path(r"C:\Program Files\Tailscale\tailscale.exe")
TAILNET = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
LEVELS = {"ok": 0, "info": 1, "unknown": 1, "warn": 2, "bad": 3}

Run = Callable[[list[str], float], tuple[int, str]]
Reg = Callable[[str, str], "dict[str, str] | None"]
Post = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]

# the services that should answer on this PC only; Basil's own port comes from his settings
WATCHED_PORTS = {11434: ("Ollama (the local brain)", "anyone on this Wi-Fi can use the local brain and see what it's "
                         "asked", "Set OLLAMA_HOST back to 127.0.0.1 (or remove it) and restart Ollama."),
                 5173: ("the HUD's dev server", "anyone on this Wi-Fi can load the HUD's source",
                        "Stop the dev server, or run it without --host."),
                 4173: ("the HUD's preview server", "anyone on this Wi-Fi can load the HUD's build",
                        "Stop the preview server, or run it without --host.")}

RUN_KEYS = (("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run"),
            ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
            ("HKLM", r"Software\Microsoft\Windows\CurrentVersion\Run"),
            ("HKLM", r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
            ("HKLM", r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"))

SECRET_PATTERNS = (
    ("An Anthropic API key", re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")),
    ("An OpenAI-style API key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}")),
    ("A GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b|github_pat_[A-Za-z0-9_]{60,}")),
    ("A Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("An AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("A Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("A private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
)
SCAN_SKIP_DIRS = {".venv", "venv", "node_modules", "dist", "data", "__pycache__", "voices", ".pytest_cache",
                  ".ruff_cache", ".mypy_cache", ".git"}
SCAN_EXT = {".py", ".ts", ".tsx", ".js", ".jsx", ".json", ".md", ".txt", ".toml", ".yaml", ".yml", ".ini", ".cfg",
            ".css", ".html", ".ps1", ".bat", ".cmd", ".sh"}
PERSONAL_FILES = {"config/google_credentials.json", "config/mcp.json", "config/ha_entities.json"}  # The user's, by design
SCAN_MAX_BYTES = 1_000_000

WINDOWS_PS = r"""
$o = @{}
try { $m = Get-MpComputerStatus -ErrorAction Stop
      $o.defender = @{ rt = [bool]$m.RealTimeProtectionEnabled; av = [bool]$m.AntivirusEnabled
                       sig = [int]$m.AntivirusSignatureAge; tamper = [bool]$m.IsTamperProtected } } catch { }
try { $o.firewall = @(Get-NetFirewallProfile -ErrorAction Stop | ForEach-Object {
          @{ name = [string]$_.Name; on = ([string]$_.Enabled -eq 'True') } }) } catch { }
try { $h = Get-HotFix -ErrorAction Stop | Where-Object { $_.InstalledOn } | Sort-Object InstalledOn -Descending |
          Select-Object -First 1
      if ($h) { $o.hotfix = $h.InstalledOn.ToString('yyyy-MM-dd') } } catch { }
try { $ts = Get-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server' -ErrorAction Stop
      if ([int]$ts.fDenyTSConnections -eq 0) {
        $port = [string](Get-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp' -ErrorAction Stop).PortNumber
        $ids = @{}
        foreach ($f in @(Get-NetFirewallPortFilter -All -ErrorAction SilentlyContinue)) {
          if (@($f.LocalPort | ForEach-Object { [string]$_ }) -contains $port) { $ids[[string]$f.InstanceID] = 1 } }
        foreach ($f in @(Get-NetFirewallServiceFilter -All -ErrorAction SilentlyContinue)) {
          if ([string]$f.Service -eq 'termservice') { $ids[[string]$f.InstanceID] = 1 } }
        $rules = @()
        foreach ($id in @($ids.Keys)) {
          $r = Get-NetFirewallRule -Name $id -ErrorAction SilentlyContinue
          if ($null -eq $r -or [string]$r.Enabled -ne 'True' -or [string]$r.Direction -ne 'Inbound' -or
              [string]$r.Action -ne 'Allow') { continue }
          $a = $r | Get-NetFirewallAddressFilter -ErrorAction SilentlyContinue
          $i = $r | Get-NetFirewallInterfaceFilter -ErrorAction SilentlyContinue
          $rules += @{ id = $id; name = [string]$r.DisplayName; profile = [string]$r.Profile
                       remote = @(if ($null -ne $a) { @($a.RemoteAddress) | Where-Object { $_ } | ForEach-Object { [string]$_ } })
                       iface = @(if ($null -ne $i) { @($i.InterfaceAlias) | Where-Object { $_ } | ForEach-Object { [string]$_ } }) } }
        $o.rdp = @{ port = $port; rules = $rules } } } catch { }
$o.admin = @{}
foreach ($p in @("$env:ProgramFiles\BasilAdmin", "$env:ProgramFiles\BasilAdmin\basil-admin-helper.ps1",
                 "$env:ProgramData\BasilAdmin", "$env:ProgramData\BasilAdmin\results")) {
  if (Test-Path -LiteralPath $p) {
    try { $acl = Get-Acl -LiteralPath $p
          $w = @(foreach ($ace in $acl.Access) {
                   if ([string]$ace.AccessControlType -eq 'Allow' -and
                       (([int64]$ace.FileSystemRights -band 0x500D0156) -ne 0)) {
                     $ace.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value } })
          $o.admin[$p] = @{ owner = $acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value
                            writers = $w } } catch { } } }
try { $t = Get-ScheduledTask -TaskPath '\Basil\' -TaskName 'AdminHelper' -ErrorAction Stop
      $o.admin_task = @{ user = [string]$t.Principal.UserId; exe = [string]$t.Actions[0].Execute
                         args = [string]$t.Actions[0].Arguments
                         triggers = @($t.Triggers | Where-Object { $null -ne $_ }).Count } } catch { }
$o.basil_tasks = @{}
foreach ($n in @('ConsoleReturn', 'LockScreen')) {
  try { $t = Get-ScheduledTask -TaskPath '\Basil\' -TaskName $n -ErrorAction Stop
        $o.basil_tasks[$n] = @{ user = [string]$t.Principal.UserId; logon = [string]$t.Principal.LogonType
                                exe = [string]$t.Actions[0].Execute; args = [string]$t.Actions[0].Arguments
                                actions = @($t.Actions | Where-Object { $null -ne $_ }).Count
                                triggers = @($t.Triggers | Where-Object { $null -ne $_ } | ForEach-Object {
                                  @{ kind = [string]$_.CimClass.CimClassName; query = [string]$_.Subscription } }) } } catch { } }
$o | ConvertTo-Json -Compress -Depth 6
"""


# ---------------------------------------------------------------------- plumbing (swapped out in tests)
def run_command(cmd: list[str], timeout: float) -> tuple[int, str]:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=flags,
                              encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f"{type(exc).__name__}: {exc}"
    return done.returncode, done.stdout or ""


def read_registry(hive: str, path: str) -> dict[str, str] | None:
    """Every value under one registry key, as text: {} when the key isn't there, None off Windows."""
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return None
    root = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}[hive]
    out: dict[str, str] = {}
    try:
        with winreg.OpenKey(root, path) as key:
            i = 0
            while True:
                try:
                    name, value, _kind = winreg.EnumValue(key, i)
                except OSError:
                    break
                out[str(name)] = str(value)
                i += 1
    except OSError:
        return {}
    return out


async def post_json(url: str, body: dict[str, Any]) -> dict[str, Any]:
    import aiohttp

    timeout = aiohttp.ClientTimeout(total=40)
    async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": UA}) as session:
        async with session.post(url, json=body) as resp:
            resp.raise_for_status()
            return await resp.json(content_type=None)


def check(cid: str, name: str, status: str, detail: str, fix: str = "", key: str = "",
          once: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {"id": cid, "name": name, "status": status, "detail": detail}
    if fix:
        out["fix"] = fix
    out["key"] = key or f"{cid}:{status}"
    if once:
        out["once"] = True  # "new since the last sweep": said once, then it's the baseline
    return out


class Knocks:
    """Requests that came with a wrong or missing token. Counts and paths only, never the token tried."""

    def __init__(self, keep: int = 2000) -> None:
        self._items: deque[tuple[float, str, str]] = deque(maxlen=keep)
        self.started = time.time()  # counts live in memory: a report says so when that is less than a day

    def add(self, via: str, path: str, now: float | None = None) -> None:
        self._items.append((time.time() if now is None else now, str(via)[:20], str(path)[:80]))

    def since(self, ts: float) -> list[tuple[float, str, str]]:
        return [k for k in self._items if k[0] >= ts]

    # ------------------------------------------------------------------ the lockout
    # After LOCK_AFTER wrong tokens inside LOCK_WINDOW_S from one source (one device: its tailnet or network
    # address), that source gets 429 for LOCK_S, so the token can't be guessed. With a short token even the right
    # one waits; a token too long to guess, and a device's own key, still get in (basil/server.py _through_lockout:
    # behind Docker or a proxy that names no device, every device shares one source).
    # Tickets and push actions never pass through here. Sources are hashed keys in memory; a restart clears them.
    LOCK_AFTER = 10
    LOCK_WINDOW_S = 60.0
    LOCK_S = 15 * 60.0
    MAX_SOURCES = 1000

    def fail(self, source: str, now: float | None = None) -> bool:
        """Count a wrong token from ``source``; True when that just locked it out."""
        now = time.time() if now is None else now
        fails = getattr(self, "_fails", None)
        if fails is None:
            fails = self._fails = {}
            self._locked: dict[str, float] = {}
            self.lockouts: deque[tuple[float, str]] = deque(maxlen=200)
        recent = [t for t in fails.get(source, []) if t > now - self.LOCK_WINDOW_S] + [now]
        fails[source] = recent[-self.LOCK_AFTER:]
        if len(fails) > self.MAX_SOURCES:  # never grow without bound: forget the quietest sources
            for key in sorted(fails, key=lambda k: fails[k][-1])[:len(fails) - self.MAX_SOURCES]:
                fails.pop(key, None)
        if len(recent) >= self.LOCK_AFTER and source not in self._locked:
            self._locked[source] = now + self.LOCK_S
            fails.pop(source, None)
            self.lockouts.append((now, source))
            return True
        return False

    def locked_for(self, source: str, now: float | None = None) -> int:
        """Seconds left on ``source``'s lockout (0 when it isn't locked out)."""
        locked = getattr(self, "_locked", None) or {}
        until = locked.get(source)
        if until is None:
            return 0
        left = until - (time.time() if now is None else now)
        if left <= 0:
            locked.pop(source, None)
            return 0
        return int(left) + 1

    def lockouts_since(self, ts: float) -> list[tuple[float, str]]:
        return [x for x in getattr(self, "lockouts", ()) if x[0] >= ts]


# ---------------------------------------------------------------------- the checks
def listeners(netstat_text: str) -> dict[int, set[str]]:
    out: dict[int, set[str]] = {}
    for line in netstat_text.splitlines():
        m = re.match(r"^\s*TCP\s+(\S+):(\d+)\s+\S+\s+LISTENING\b", line, re.I)
        if m:
            out.setdefault(int(m.group(2)), set()).add(m.group(1).strip("[]"))
    return out


def reach(addr: str) -> str:
    """'local' (this PC only), 'tailnet' (the user's own devices) or 'network' (every network, or a Wi-Fi address)."""
    try:
        ip = ipaddress.ip_address(addr.split("%", 1)[0])
    except ValueError:
        return "network"
    if ip.is_loopback:
        return "local"
    if any(ip in net for net in TAILNET):
        return "tailnet"
    return "network"


def check_exposure(netstat_text: str, basil_port: int) -> list[dict[str, Any]]:
    ports = listeners(netstat_text)
    out = []
    where = {reach(a) for a in ports.get(basil_port, set())}
    if not where:
        out.append(check("exposure_basil", "Basil on the network", "unknown",
                         f"Couldn't see Basil listening on port {basil_port}."))
    elif "network" in where:
        out.append(check("exposure_basil", "Basil on the network", "bad",
                         f"Basil is listening on every network (port {basil_port}), so anyone on this Wi-Fi can reach "
                         "his API and try tokens.",
                         "Set BASIL_HOST back to 127.0.0.1 in .env (the user edits .env) and restart Basil; the phone "
                         "keeps working through Tailscale."))
    else:
        out.append(check("exposure_basil", "Basil on the network", "ok",
                         "Basil answers on this PC only; the phone reaches him through Tailscale."))
    for port, (label, risk, fix) in WATCHED_PORTS.items():
        addrs = ports.get(port)
        if not addrs:
            continue
        if any(reach(a) == "network" for a in addrs):
            out.append(check(f"exposure_{port}", f"{label[:1].upper()}{label[1:]} on the network", "warn",
                             f"{label[:1].upper()}{label[1:]} is listening on every network (port {port}): {risk}.",
                             fix))
        else:
            out.append(check(f"exposure_{port}", f"{label[:1].upper()}{label[1:]} on the network", "ok",
                             f"{label[:1].upper()}{label[1:]} answers on this PC only."))
    return out


def check_tailscale(run: Run, basil_port: int, exe: Path = TAILSCALE) -> dict[str, Any]:
    name = "The phone path (Tailscale)"
    if not exe.exists():
        return check("tailscale", name, "info", "Tailscale isn't installed, so the phone can't reach Basil away "
                     "from home.")
    code, out = run([str(exe), "serve", "status", "--json"], 15)
    if code != 0:
        return check("tailscale", name, "unknown", "Tailscale didn't answer (it may be stopped or signed out).")
    try:
        data = json.loads(out.strip() or "{}")
    except ValueError:
        return check("tailscale", name, "unknown", "Couldn't read Tailscale's serve status.")
    funnel = sorted(h for h, on in (data.get("AllowFunnel") or {}).items() if on)
    if funnel:
        return check("tailscale", name, "bad",
                     f"Tailscale Funnel is on ({', '.join(funnel)}), so Basil is reachable from the open internet, "
                     "not just your own devices.",
                     "Turn Funnel off in Tailscale (tailscale funnel status shows it) and keep serve on; the phone "
                     "keeps working over the tailnet.")
    if f":{basil_port}" in json.dumps(data.get("Web") or {}):
        return check("tailscale", name, "ok", "Tailscale serves Basil to your own devices only (tailnet), never "
                     "the internet.")
    return check("tailscale", name, "info", "Tailscale isn't serving Basil, so the phone can't reach him away "
                 "from home.")


def check_token(token: str, query_until: str | None, today: date) -> list[dict[str, Any]]:
    name = "The API token"
    if not token:
        main = check("token", name, "bad", "Basil's API has no token, so anything that reaches him through "
                     "Tailscale can use him.",
                     "Put a long random BASIL_API_TOKEN in .env (the user edits .env) and restart Basil.")
    elif len(token) < 24:
        main = check("token", name, "warn", "Basil's API token is short enough to guess.",
                     "Make a new one of 32 or more random characters in .env (the user edits .env), then update the "
                     "phone and the tablet.")
    else:
        main = check("token", name, "ok", "Basil's API token is set and long.")
    out = [main]
    if query_until:
        try:
            until = date.fromisoformat(query_until)
        except ValueError:
            until = None
        if until and today <= until:
            out.append(check("query_token", "Old token links", "info",
                             f"Old links with ?token= in them keep working until {until:%b} {until.day}, "
                             f"{until.year}; after that only short-lived tickets do (tokens in links end up in "
                             "browser history)."))
    return out


def check_knocks(knocks: Knocks | None, now: float) -> dict[str, Any]:
    name = "Wrong-token knocks"
    if knocks is None:
        return check("knocks", name, "unknown", "Basil isn't counting wrong-token requests.")
    recent = knocks.since(now - 86400)
    locks = knocks.lockouts_since(now - 86400) if hasattr(knocks, "lockouts_since") else []
    if locks:
        n = len(locks)
        return check("knocks", name, "warn",
                     f"{n} lockout{'s' if n != 1 else ''} in the last day: a device sent {Knocks.LOCK_AFTER} wrong "
                     f"tokens inside a minute and was refused for 15 minutes ({len(recent)} wrong-token requests in "
                     "all).", "If it isn't the tablet or an old phone bookmark, make a new token (the user edits .env).",
                     key="knocks:lockout", once=True)  # gone after a restart doesn't mean fixed
    if not recent:
        up = now - getattr(knocks, "started", 0.0)
        span = f"since Basil started {max(1, round(up / 3600))} h ago (earlier ones aren't kept)" \
            if 0 <= up < 86400 else "in the last day"
        return check("knocks", name, "ok", f"No requests with a wrong or missing token {span}.")
    path, _n = Counter(k[2] for k in recent).most_common(1)[0]
    via, _m = Counter(k[1] for k in recent).most_common(1)[0]
    n = len(recent)
    if n < KNOCKS_WARN:
        return check("knocks", name, "info", f"{n} request{'s' if n != 1 else ''} with a wrong or missing token in "
                     f"the last day, mostly {path} (often an old bookmark or a device with a stale token).")
    return check("knocks", name, "warn",
                 f"{n} requests with a wrong or missing token in the last day ({via}), mostly {path}: something is "
                 "guessing, or a device has a stale token.",
                 "If it isn't the tablet or an old phone bookmark, make a new token (the user edits .env).",
                 key="knocks:warn")


def check_windows(facts: dict[str, Any] | None, today: date) -> list[dict[str, Any]]:
    if facts is None:
        return [check("windows", "Windows security", "unknown", "Couldn't read Windows' security status.")]
    out = []
    d = facts.get("defender")
    if not isinstance(d, dict):
        out.append(check("defender", "Microsoft Defender", "unknown", "Couldn't read Defender's status."))
    elif not d.get("av") or not d.get("rt"):
        out.append(check("defender", "Microsoft Defender", "bad", "Microsoft Defender's real-time protection is off.",
                         "Turn it back on: Windows Security, Virus & threat protection."))
    elif int(d.get("sig") or 0) > SIGNATURE_WARN_DAYS:
        out.append(check("defender", "Microsoft Defender", "warn",
                         f"Defender's virus definitions are {int(d['sig'])} days old.",
                         "Windows Security, Virus & threat protection, Check for updates."))
    else:
        age = int(d.get("sig") or 0)
        note = "" if d.get("tamper", True) else " Tamper protection is off."
        out.append(check("defender", "Microsoft Defender", "ok",
                         f"Defender is on, with definitions from {'today' if age == 0 else f'{age} days ago'}.{note}"))
    fw = facts.get("firewall")
    if isinstance(fw, dict):
        fw = [fw]
    if not isinstance(fw, list) or not fw:
        out.append(check("firewall", "The firewall", "unknown", "Couldn't read the firewall's status."))
    else:
        off = [str(p.get("name") or "?") for p in fw if isinstance(p, dict) and not p.get("on")]
        if off:
            out.append(check("firewall", "The firewall", "bad",
                             f"The Windows firewall is off for {' and '.join(off)} networks"
                             f"{' (that is the one airports and cafes use)' if 'Public' in off else ''}.",
                             "Turn it back on: Windows Security, Firewall & network protection.",
                             key="firewall:" + ",".join(sorted(off))))
        else:
            out.append(check("firewall", "The firewall", "ok", "The firewall is on for every network type."))
    hotfix = facts.get("hotfix")
    try:
        last = date.fromisoformat(str(hotfix)) if hotfix else None
    except ValueError:
        last = None
    if last is None:
        out.append(check("updates", "Windows updates", "unknown", "Couldn't read when Windows last updated."))
    elif (today - last).days > UPDATE_WARN_DAYS:
        out.append(check("updates", "Windows updates", "warn",
                         f"The last Windows update was {(today - last).days} days ago ({last:%b} {last.day}).",
                         "Settings, Windows Update, Check for updates, and restart when it asks."))
    else:
        out.append(check("updates", "Windows updates", "ok", f"Windows last updated {last:%b} {last.day}."))
    return out


def tailnet_only(addresses: Any) -> bool:
    """True when every remote address a firewall rule admits is one of the user's tailnet's (100.64.0.0/10 or
    fd7a:115c:a1e0::/48). "Any", "LocalSubnet", "Internet", a Wi-Fi range, or nothing readable is not."""
    items = [addresses] if isinstance(addresses, str) else list(addresses or [])
    items = [str(a).strip() for a in items if str(a).strip()]
    if not items:
        return False
    for item in items:
        try:
            if "-" in item:  # a range: both ends inside the same tailnet block
                lo, hi = (ipaddress.ip_address(x.strip()) for x in item.split("-", 1))
                if not any(lo in net and hi in net for net in TAILNET):
                    return False
                continue
            net = ipaddress.ip_network(item, strict=False)  # 1.2.3.4, a CIDR, or Windows' 100.64.0.0/255.192.0.0
        except ValueError:
            return False  # a keyword such as Any, LocalSubnet or Internet
        if not any(net.version == t.version and net.subnet_of(t) for t in TAILNET):  # type: ignore[arg-type]
            return False
    return True


def check_rdp(reg: Reg, facts: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Remote Desktop: off is fine; on is fine only for the user's own tailnet, with Network Level Authentication.

    ``facts`` (from WINDOWS_PS, read only while Remote Desktop is on) lists every enabled inbound allow rule for
    its port or its service, with the remote addresses each one admits."""
    deny = (reg("HKLM", r"SYSTEM\CurrentControlSet\Control\Terminal Server") or {}).get("fDenyTSConnections")
    name = "Remote Desktop"
    if deny == "1":
        return check("rdp", name, "ok", "Remote Desktop is off.")
    if deny != "0":
        return None
    tcp = reg("HKLM", r"SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp") or {}
    if tcp.get("UserAuthentication") == "0":
        return check("rdp", name, "bad", "Remote Desktop is on without Network Level Authentication, so whoever "
                     "reaches it gets a Windows sign-in screen before proving who they are.",
                     "Say \"Basil, turn Remote Desktop on\" (it turns NLA back on), or Settings, System, Remote "
                     "Desktop, Require devices to use Network Level Authentication.", key="rdp:no_nla")
    rules = facts.get("rules") if isinstance(facts, dict) else None
    if rules is None:
        return check("rdp", name, "warn", "Remote Desktop is on, and this sweep couldn't read the firewall to "
                     "confirm that only your tailnet can reach it.",
                     "Say \"Basil, turn Remote Desktop off\" unless you're using it.", key="rdp:warn")
    if isinstance(rules, dict):
        rules = [rules]
    rules = [r for r in rules if isinstance(r, dict)]
    port = str((facts or {}).get("port") or tcp.get("PortNumber") or "3389")
    wide = [r for r in rules if not tailnet_only(r.get("remote"))]
    if wide:
        names = sorted({str(r.get("name") or r.get("id") or "?") for r in wide})
        public = any(p in str(r.get("profile") or "") for r in wide for p in ("Public", "Any"))
        where = ("any network this PC joins, public Wi-Fi included" if public
                 else "your home network and any other network marked private")
        return check("rdp", name, "bad" if public else "warn",
                     f"Remote Desktop is on and reachable from {where}: {', '.join(names[:3])}"
                     f"{f' and {len(names) - 3} more' if len(names) > 3 else ''} "
                     f"let{'s' if len(names) == 1 else ''} in more than your tailnet.",
                     "Say \"Basil, turn Remote Desktop on\" (it switches those rules off and keeps only the "
                     "Tailscale one), or \"Basil, turn Remote Desktop off\".",
                     key="rdp:open:" + ",".join(sorted(str(r.get("id") or "?") for r in wide)))
    if not rules:
        return check("rdp", name, "info", "Remote Desktop is on, but no firewall rule lets anything reach it, not "
                     "even your tailnet.")
    return check("rdp", name, "ok", f"Remote Desktop is on for your own devices over Tailscale only (port {port}), "
                 "with Network Level Authentication.")


def check_registry(reg: Reg, rdp: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    sac = reg("HKLM", r"SYSTEM\CurrentControlSet\Control\CI\Policy")
    if sac is None:
        return []
    out = []
    state = sac.get("VerifiedAndReputablePolicyState")
    if state == "1":
        out.append(check("sac", "Smart App Control", "ok", "Smart App Control is on."))
    elif state == "2":
        out.append(check("sac", "Smart App Control", "info", "Smart App Control is in evaluation mode."))
    elif state == "0":
        out.append(check("sac", "Smart App Control", "warn", "Smart App Control is off. It can't be turned back on "
                         "without resetting Windows, so treat new downloads with more care."))
    else:
        out.append(check("sac", "Smart App Control", "unknown", "Couldn't read Smart App Control's state."))
    uac = (reg("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System") or {}).get("EnableLUA")
    if uac == "0":
        out.append(check("uac", "User Account Control", "bad", "User Account Control is off, so any program can "
                         "make itself an administrator.", "Turn UAC back on (Control Panel, User Accounts) and "
                         "restart."))
    elif uac == "1":
        out.append(check("uac", "User Account Control", "ok", "User Account Control is on."))
    remote = check_rdp(reg, rdp)
    if remote is not None:
        out.append(remote)
    return out


def startup_items(reg: Reg, dirs: list[Path]) -> dict[str, str] | None:
    items: dict[str, str] = {}
    seen_registry = False
    for hive, path in RUN_KEYS:
        values = reg(hive, path)
        if values is None:
            continue
        seen_registry = True
        where = "RunOnce" if path.endswith("RunOnce") else "Run"
        for name, command in values.items():
            items[f"{hive} {where}: {name}"] = " ".join(command.split())[:200]
    for folder in dirs:
        try:
            for f in sorted(folder.iterdir()):
                if f.is_file() and f.name.lower() != "desktop.ini":
                    items[f"Startup folder: {f.name}"] = str(f)[:200]
        except OSError:
            continue
    return items if (seen_registry or items) else None


def check_startup(items: dict[str, str] | None, before: dict[str, str] | None) -> list[dict[str, Any]]:
    name = "Programs that start at sign-in"
    if items is None:
        return [check("startup", name, "unknown", "Couldn't read what starts at sign-in.")]
    if before is None:
        return [check("startup", name, "ok", f"{len(items)} programs start at sign-in; this sweep is the baseline.")]
    def program(value: str) -> str:  # an update's new version folder isn't a new program
        return re.sub(r"\d+(?:[._]\d+)+", "N", str(value).lower())

    new = [k for k in items if k not in before]
    moved = [k for k in items if k in before and program(items[k]) != program(before[k])]
    if not new and not moved:
        return [check("startup", name, "ok", f"{len(items)} programs start at sign-in, none new since the last "
                      "sweep.")]
    out = []
    for k in new[:5]:
        out.append(check("startup", name, "warn", f"New at sign-in since the last sweep: {k} ({items[k][:120]}).",
                         "If you didn't just install something that explains it, look it up before your next "
                         "restart.", key=f"startup:{k}", once=True))
    for k in moved[:5]:
        out.append(check("startup", name, "warn", f"{k} now starts a different program than at the last sweep: "
                         f"{items[k][:120]}.", "If you didn't just install or move it, look it up before your next "
                         "restart.", key=f"startup:moved:{k}", once=True))
    return out


def scan_secrets(root: Path, exact: dict[str, str]) -> list[dict[str, Any]]:
    """Secret-shaped strings in Basil's own files. The tests are allowed fake keys, but never a real one."""
    hits: list[dict[str, Any]] = []
    files: list[Path] = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SCAN_SKIP_DIRS)  # never walk .venv or node_modules
        files.extend(Path(folder) / n for n in sorted(names) if Path(n).suffix.lower() in SCAN_EXT)
    for p in files:
        rel_parts = p.relative_to(root).parts
        rel = "/".join(rel_parts)
        if p.name.startswith(".env") or p.name == "package-lock.json" or rel in PERSONAL_FILES:
            continue
        try:
            if p.stat().st_size > SCAN_MAX_BYTES:
                continue
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        in_tests = rel_parts[0] == "tests"
        for i, line in enumerate(lines, 1):
            found = [label for label, value in exact.items() if value and value in line]
            if not in_tests:
                found += [label for label, rx in SECRET_PATTERNS if rx.search(line)]
            for label in dict.fromkeys(found):
                hits.append(check("secrets", "Secrets in Basil's files", "bad", f"{label} is pasted into {rel} "
                                  f"(line {i}).", "Move it into .env (the user edits .env), then make a new one: a key that "
                                  "sat in a file counts as seen.", key=f"secret:{rel}:{label}"))
                if len(hits) >= 10:
                    return hits
    return hits


def check_gate(results: list[dict[str, Any]] | None) -> dict[str, Any]:
    from ..gateproof import summary

    name = "The lock and garage gate"
    if results is None:
        return check("gate", name, "unknown", "The gate proof hasn't run yet.")
    s = summary(results)
    if not s["ok"]:
        return check("gate", name, "bad", s["text"], "Nothing unlocks or opens on its own; fix that device's mapping "
                     "before it's used.")
    return check("gate", name, "ok", f"Gate: {s['value']}.")


def python_packages() -> list[tuple[str, str]]:
    from importlib import metadata

    seen: dict[str, tuple[str, str]] = {}
    for dist in metadata.distributions():
        name = str(dist.metadata.get("Name") or "").strip()
        if name and dist.version:
            seen[name.lower()] = (name, str(dist.version))
    return sorted(seen.values(), key=lambda t: t[0].lower())


def npm_packages(lock: Path) -> list[tuple[str, str, bool]]:
    """(name, version, dev only) for every package the HUD's lockfile installs."""
    try:
        data = json.loads(lock.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out: dict[tuple[str, str], bool] = {}
    for path, info in (data.get("packages") or {}).items():
        if not path.startswith("node_modules/") or not isinstance(info, dict) or not info.get("version"):
            continue
        key = (path.rsplit("node_modules/", 1)[1], str(info["version"]))
        out[key] = out.get(key, True) and bool(info.get("dev"))
    return [(n, v, dev) for (n, v), dev in sorted(out.items())]


async def osv_vulns(post: Post, ecosystem: str, packages: list[tuple[str, str]]) -> dict[tuple[str, str], list[str]]:
    found: dict[tuple[str, str], list[str]] = {}
    for start in range(0, len(packages), 500):
        chunk = packages[start:start + 500]
        body = {"queries": [{"package": {"name": n, "ecosystem": ecosystem}, "version": v} for n, v in chunk]}
        data = await post(OSV_BATCH, body)
        for (n, v), result in zip(chunk, data.get("results") or []):
            ids = [str(x.get("id")) for x in (result or {}).get("vulns") or [] if isinstance(x, dict) and x.get("id")]
            if ids:
                found[(n, v)] = ids
    return found


def _listing(found: dict[tuple[str, str], list[str]], limit: int = 4) -> str:
    parts = [f"{n} {v} ({', '.join(ids[:2])}{'…' if len(ids) > 2 else ''})" for (n, v), ids in list(found.items())[:limit]]
    more = f", and {len(found) - limit} more" if len(found) > limit else ""
    return ", ".join(parts) + more


async def check_deps(post: Post, root: Path, pkgs: Callable[[], list[tuple[str, str]]] = python_packages) -> list[dict[str, Any]]:
    out = []
    try:
        py = await osv_vulns(post, "PyPI", pkgs())
    except Exception as exc:  # noqa: BLE001 - offline, or OSV is down: try again next sweep
        log.info("OSV check failed: %s", exc)
        return [check("deps", "Known-vulnerable packages", "unknown",
                      "Couldn't reach the vulnerability database (OSV); it tries again next sweep.")]
    if py:
        out.append(check("deps_python", "Basil's Python packages", "warn",
                         f"{len(py)} of Basil's Python packages have published vulnerabilities: {_listing(py)}.",
                         "Queue the upgrades for Basil's overnight builder (it runs the tests first).",
                         key="deps:python:" + ",".join(sorted(f"{n}=={v}" for n, v in py))))
        out[-1]["pkgs"] = [[n, v, ids] for (n, v), ids in py.items()]  # what depupgrades plans from
    else:
        out.append(check("deps_python", "Basil's Python packages", "ok",
                         "None of Basil's Python packages has a published vulnerability."))
    npm = npm_packages(root / "hud" / "package-lock.json")
    if npm:
        try:
            found = await osv_vulns(post, "npm", [(n, v) for n, v, _dev in npm])
        except Exception as exc:  # noqa: BLE001
            log.info("OSV npm check failed: %s", exc)
            found = None
        dev_only = {(n, v) for n, v, dev in npm if dev}
        if found is None:
            out.append(check("deps_npm", "The HUD's npm packages", "unknown", "Couldn't check the HUD's packages."))
        elif any(k not in dev_only for k in found):
            shipped = {k: ids for k, ids in found.items() if k not in dev_only}
            out.append(check("deps_npm", "The HUD's npm packages", "warn",
                             f"{len(shipped)} of the HUD's packages that ship to the browser have published "
                             f"vulnerabilities: {_listing(shipped)}.",
                             "Queue the upgrades for Basil's overnight builder (it rebuilds and tests the HUD).",
                             key="deps:npm:" + ",".join(sorted(f"{n}@{v}" for n, v in shipped))))
            out[-1]["pkgs"] = [[n, v, ids] for (n, v), ids in shipped.items()]
        elif found:
            out.append(check("deps_npm", "The HUD's npm packages", "info",
                             f"{len(found)} build-tool packages have advisories ({_listing(found, 3)}); they run only "
                             "when the HUD is built, never in the browser."))
        else:
            out.append(check("deps_npm", "The HUD's npm packages", "ok",
                             "None of the HUD's packages has a published vulnerability."))
    return out


def check_skills(skills_dir: Path | None) -> dict[str, Any]:
    """Approved skills whose file changed after the user approved it. Basil already switches such a skill off (its
    hash no longer matches, so it's back to pending); this makes sure the user hears that it happened."""
    import hashlib
    import json

    name = "Approved skills unchanged"
    if not skills_dir:
        return check("skills", name, "unknown", "Basil has no skills folder.")
    try:
        approvals = json.loads((Path(skills_dir) / ".approvals.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return check("skills", name, "ok", "No skills have been approved yet.")
    except (OSError, ValueError):
        return check("skills", name, "warn", "The skill approvals file can't be read.",
                     "Re-approve the skills in Basil → Skills.", key="skills:unreadable")
    changed = []
    for skill, rec in sorted(approvals.items()) if isinstance(approvals, dict) else []:
        path = Path(skills_dir) / f"{skill}.py"
        if not path.is_file():
            continue  # deleted: it's gone from the registry with its file
        digest = hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest()
        if digest != (rec or {}).get("sha256"):
            changed.append(skill)
    if changed:
        return check("skills", name, "warn",
                     f"{', '.join(changed[:3])}{f' and {len(changed) - 3} more' if len(changed) > 3 else ''} "
                     f"changed after you approved {'it' if len(changed) == 1 else 'them'}, "
                     "so Basil switched it off until you look at it again.",
                     "Read the change in Basil → Skills and approve it again if it's right.",
                     key="skills:changed:" + ",".join(changed))
    return check("skills", name, "ok", f"All {len(approvals)} approved skill{'s' if len(approvals) != 1 else ''} "
                 "match what you approved.")


ADMIN_TRUSTED = frozenset({"S-1-5-18", "S-1-5-32-544",  # SYSTEM, Administrators, TrustedInstaller
                           "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"})


def _when(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%a %b %d %I:%M %p").replace(" 0", " ")
    except (TypeError, ValueError, OSError):
        return "an unknown time"


def check_admin_helper(snap: dict[str, Any] | None, acl: dict[str, Any] | None, task: dict[str, Any] | None,
                       now: float) -> list[dict[str, Any]]:
    """Basil's admin helper (pcadmin.py): everything it did, Basil sent after the user's yes; only administrators can
    change its script, its folders or its task; and it's the copy setup installed. ``snap`` is
    AdminHelper.snapshot(); ``acl`` and ``task`` come from WINDOWS_PS (owners, writers, the task's action)."""
    name = "Basil's admin helper"
    if not snap or not snap.get("installed"):
        return [check("admin_helper", name, "info", "Not set up, so Basil can't make admin changes (restarting "
                      "services, updates, Remote Desktop). Setup is one UAC prompt you answer.",
                      "Run scripts\\admin\\setup-admin-helper.ps1 from Basil's folder.")]
    info = snap["installed"]
    out: list[dict[str, Any]] = []
    installed_sha = str(info.get("sha256") or "")
    helper_sha = str(snap.get("helper_sha256") or "")
    tampered = bool(helper_sha and installed_sha and helper_sha != installed_sha)
    if not helper_sha:
        out.append(check("admin_helper", name, "warn", "The admin helper's script is gone, so Basil can't make admin "
                         "changes.", "Run the setup again.", key="admin_helper:missing"))
    elif tampered:
        out.append(check("admin_helper", name, "bad", "The admin helper's script changed after setup installed it, "
                         "and it runs as SYSTEM. Only an administrator could have changed it.",
                         "Run the setup again (it reinstalls the reviewed copy), then a full scan in Windows Security.",
                         key="admin_helper:changed"))
    loose = []
    for path, facts in (acl or {}).items() if isinstance(acl, dict) else []:
        if not isinstance(facts, dict):
            continue
        short = "\\".join(str(path).split("\\")[-2:])
        if str(facts.get("owner") or "") not in ADMIN_TRUSTED:
            loose.append(f"{short} is owned by {facts.get('owner')}")
        writers = facts.get("writers") or []
        writers = [writers] if isinstance(writers, str) else writers
        extra = sorted({str(w) for w in writers if str(w) not in ADMIN_TRUSTED})
        if extra:
            loose.append(f"{short} can be changed by {', '.join(extra)}")
    if loose:
        out.append(check("admin_helper", name, "bad", "Someone other than administrators could change what the "
                         f"admin helper runs as SYSTEM: {'; '.join(loose[:3])}.",
                         "Run the setup again; it resets those permissions.", key="admin_helper:acl"))
    if not isinstance(task, dict):
        out.append(check("admin_helper", name, "warn", "The admin helper's scheduled task is gone, so Basil can't make "
                         "admin changes.", "Run the setup again.", key="admin_helper:task_missing"))
    else:
        user = str(task.get("user") or "").upper()
        exe = str(task.get("exe") or "").lower()
        args = str(task.get("args") or "").lower()
        as_system = user in {"SYSTEM", "S-1-5-18", "NT AUTHORITY\\SYSTEM"}
        runs_helper = exe.endswith("\\windowspowershell\\v1.0\\powershell.exe") and \
            "\\basiladmin\\basil-admin-helper.ps1" in args and " -command" not in args
        if not as_system or not runs_helper or int(task.get("triggers") or 0):
            out.append(check("admin_helper", name, "bad", "The admin helper's scheduled task was changed: it runs "
                             f"{(exe or '?')} {args[:120]} as {user or '?'}"
                             f"{', on a schedule' if int(task.get('triggers') or 0) else ''}.",
                             "Run the setup again; it puts the task back.", key="admin_helper:task_changed"))
    rids = set(snap.get("rids") or ())
    last: dict[str, dict[str, Any]] = {}
    nameless = []
    for row in snap.get("audit") or []:
        if not isinstance(row, dict) or row.get("origin") != "inbox":
            continue
        if row.get("id"):
            last[str(row["id"])] = row
        elif row.get("status") == "refused":
            nameless.append(row)
    ran = [r for r in last.values() if r.get("action") != "selftest" and r.get("id") not in rids
           and r.get("status") in ("started", "running", "done", "failed", "error")]
    if ran:
        first = ran[0]
        out.append(check("admin_helper", name, "bad",
                         f"The admin helper ran {first.get('action')} ({_when(first.get('ts'))})"
                         f"{f' and {len(ran) - 1} more' if len(ran) > 1 else ''} without a yes from you in Basil. "
                         "Something else on this PC may be using it.",
                         "Say \"Basil, hands off my computer\", run a full scan in Windows Security, and remove the "
                         "helper (setup-admin-helper.ps1 -Uninstall) until it's explained.",
                         key="admin_helper:unconfirmed:" + ",".join(sorted(str(r.get("id")) for r in ran))))
    probes = [r for r in last.values() if r.get("status") == "refused" and r.get("id") not in rids
              and r.get("action") != "selftest"] + nameless
    if probes:
        reasons = sorted({str(r.get("summary") or "refused")[:60] for r in probes})
        out.append(check("admin_helper", name, "warn",
                         f"The admin helper refused {len(probes)} request{'s' if len(probes) != 1 else ''} this week "
                         f"that Basil didn't send ({'; '.join(reasons[:3])}).",
                         "If it wasn't you testing, something on this PC is knocking: run a full scan in Windows "
                         "Security.", key="admin_helper:probes:" + str(len(probes))))
    if not out:
        day = [r for r in last.values() if r.get("action") != "selftest" and r.get("status") in ("done", "failed")
               and float(r.get("ts") or 0) >= now - 86400]
        version = info.get("version") or "?"
        if day:
            acts = ", ".join(sorted({str(r.get("action")) for r in day}))
            detail = (f"Set up (version {version}): {len(day)} admin change{'s' if len(day) != 1 else ''} in the last "
                      f"day, each after your yes ({acts}).")
        else:
            detail = f"Set up (version {version}): no admin changes in the last day."
        out.append(check("admin_helper", name, "ok", detail))
    repo_sha = str(snap.get("repo_sha256") or "")
    if repo_sha and installed_sha and repo_sha != installed_sha and not tampered:
        out.append(check("admin_helper_update", "Basil's admin helper version", "info",
                         "Basil's code has a newer admin helper than the one installed.",
                         "Run the setup again to install it (one UAC prompt).", key=f"admin_helper_update:{repo_sha[:12]}"))
    return out


SYSTEM_NAMES = frozenset({"SYSTEM", "S-1-5-18", "NT AUTHORITY\\SYSTEM"})
CONSOLE_RETURN_PER_HOUR = 6  # the helper's own limit ($script:ConsoleReturnPerHour in basil-admin-helper.ps1)


def _most_in_an_hour(stamps: list[float]) -> int:
    """The most of these times that fall inside any one hour."""
    ordered, start, best = sorted(stamps), 0, 0
    for end, t in enumerate(ordered):
        while t - ordered[start] > 3600:
            start += 1
        best = max(best, end - start + 1)
    return best


def check_console_return(snap: dict[str, Any] | None, tasks: dict[str, Any] | None,
                         now: float) -> list[dict[str, Any]]:
    """Back to the desk screen after Remote Desktop (the admin helper's console-return job). Its two tasks are the
    ones setup made: \\Basil\\ConsoleReturn runs the helper as SYSTEM on Windows' "session disconnected" event, and
    \\Basil\\LockScreen locks the user's session from inside it. It never moved his session more often than its own limit,
    and it hasn't switched itself off. No check when setup didn't turn it on. ``snap`` is AdminHelper.snapshot();
    ``tasks`` comes from WINDOWS_PS (basil_tasks)."""
    info = (snap or {}).get("installed") or {}
    cfg = info.get("console_return") if isinstance(info, dict) else None
    if not isinstance(cfg, dict):
        return []
    name = "Back to the desk screen after Remote Desktop"
    tasks = tasks if isinstance(tasks, dict) else {}
    out: list[dict[str, Any]] = []
    changed: list[str] = []
    missing: list[str] = []
    ret = tasks.get("ConsoleReturn")
    if not isinstance(ret, dict):
        missing.append("\\Basil\\ConsoleReturn")
    else:
        args = str(ret.get("args") or "").lower()
        triggers = ret.get("triggers") or []
        triggers = [triggers] if isinstance(triggers, dict) else list(triggers)
        query = str(triggers[0].get("query") or "").lower() if len(triggers) == 1 and isinstance(triggers[0], dict) else ""
        fine = (str(ret.get("user") or "").upper() in SYSTEM_NAMES
                and str(ret.get("exe") or "").lower().endswith("\\windowspowershell\\v1.0\\powershell.exe")
                and "\\basiladmin\\basil-admin-helper.ps1" in args and args.rstrip().endswith("-mode console_return")
                and " -command" not in args and int(ret.get("actions") or 1) == 1
                and "terminalservices-localsessionmanager/operational" in query
                and re.search(r"eventid\s*=\s*24\b", query) is not None)
        if not fine:
            changed.append(f"\\Basil\\ConsoleReturn runs {ret.get('exe') or '?'} {args[:100]} as {ret.get('user') or '?'} "
                           f"on {len(triggers)} trigger{'s' if len(triggers) != 1 else ''}")
    lock = tasks.get("LockScreen")
    if not isinstance(lock, dict):
        missing.append("\\Basil\\LockScreen")
    else:
        who = str(lock.get("user") or "").upper()
        mine = {str(cfg.get("sid") or "").upper(), str(cfg.get("user") or "").upper()} - {""}
        fine = ((who in mine or who.split("\\")[-1] in mine)
                and str(lock.get("logon") or "").lower().startswith("interactive")
                and str(lock.get("exe") or "").lower().endswith("\\system32\\rundll32.exe")
                and str(lock.get("args") or "").strip().lower() == "user32.dll,lockworkstation"
                and not (lock.get("triggers") or []) and int(lock.get("actions") or 1) == 1)
        if not fine:
            changed.append(f"\\Basil\\LockScreen runs {lock.get('exe') or '?'} {str(lock.get('args') or '')[:80]} as "
                           f"{lock.get('user') or '?'}")
    if changed:
        out.append(check("console_return", name, "bad", "A task that runs as SYSTEM or inside your session was changed: "
                         + "; ".join(changed) + ". Only an administrator could have changed it.",
                         "Run the setup again; it puts both tasks back.", key="console_return:task_changed"))
    elif missing:
        out.append(check("console_return", name, "warn", f"{' and '.join(missing)} "
                         f"{'is' if len(missing) == 1 else 'are'} gone, so your session stays disconnected after Remote "
                         "Desktop, and Basil can't hear or speak at the desk until you sign in there.",
                         "Run the setup again.", key="console_return:task_missing"))
    rows = [r for r in (snap or {}).get("audit") or [] if isinstance(r, dict) and r.get("origin") == "event"
            and r.get("action") == "console_return"]
    most = _most_in_an_hour([float(r.get("ts") or 0) for r in rows if r.get("status") in ("done", "failed")])
    if most > CONSOLE_RETURN_PER_HOUR:
        out.append(check("console_return", name, "bad", f"The admin helper moved your session {most} times within an "
                         f"hour; its own limit is {CONSOLE_RETURN_PER_HOUR}. Something changed the helper or its state.",
                         "Run a full scan in Windows Security, then the setup again.",
                         key=f"console_return:over_limit:{most}"))
    state = (snap or {}).get("console_return")
    off = str(state.get("disabled") or "") if isinstance(state, dict) else ""
    failed = [r for r in rows if r.get("status") == "failed"]
    if off:
        out.append(check("console_return", name, "warn", f"It switched itself off: {off}. Until it's back on, your "
                         "session stays disconnected after Remote Desktop until you sign in at the desk.",
                         "Run the setup again to switch it back on; tell Claude if it happens twice.",
                         key="console_return:off"))
    elif failed:
        last = failed[-1]
        out.append(check("console_return", name, "warn", f"It failed {len(failed)} time{'s' if len(failed) != 1 else ''} "
                         f"this week. The last one ({_when(last.get('ts'))}): {str(last.get('summary') or '')[:160]}",
                         "Nothing to do if the next Remote Desktop session ends normally.",
                         key=f"console_return:failed:{len(failed)}"))
    if not out:
        done = [r for r in rows if r.get("status") == "done"]
        detail = (f"On: put your session back on the desk screen {len(done)} time{'s' if len(done) != 1 else ''} this "
                  "week after Remote Desktop, locked each time." if done else
                  "On: when Remote Desktop ends, your session goes back on the desk screen, locked. Not needed this week.")
        out.append(check("console_return", name, "ok", detail))
    return out


# ---------------------------------------------------------------------- the watch
def check_logs(db: Any) -> dict[str, Any]:
    broken = [f"{name}: {why}" for table, name in (("gate_log", "Gate log"), ("actions", "Action log"))
              if (why := chainlog.verify(db, table))]
    if broken:
        return check("logs", "Tamper-evident logs", "bad", ". ".join(broken) + ".",
                     "Compare with the newest backup before trusting these logs.", key="logs:" + "|".join(broken))
    return check("logs", "Tamper-evident logs", "ok", "The gate log and action log chains add up.")


class SecurityWatch:
    def __init__(self, db: Any, clock: Any, root: Path, settings: Any, *,
                 gate_fn: Callable[[], list[dict[str, Any]] | None] | None = None, knocks: Knocks | None = None,
                 run: Run = run_command, reg: Reg = read_registry, post: Post = post_json,
                 startup_dirs: list[Path] | None = None, platform: str = sys.platform,
                 tailscale: Path = TAILSCALE, packages: Callable[[], list[tuple[str, str]]] = python_packages) -> None:
        self.db = db
        self.clock = clock
        self.root = Path(root)
        self.settings = settings
        self.gate_fn = gate_fn
        self.knocks = knocks
        self.run = run
        self.reg = reg
        self.post = post
        self.platform = platform
        self.tailscale = tailscale
        self.packages = packages
        if startup_dirs is None:
            startup_dirs = [Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup",
                            Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft/Windows/Start Menu/Programs/StartUp"]
        self.startup_dirs = startup_dirs
        # set by server.create_app: (method, path) for every live route, for the door drift check (T10)
        self.routes_fn: Callable[[], list[tuple[str, str]]] | None = None
        # set by the app: Basil's admin helper (pcadmin.AdminHelper), whose audit log the sweep checks
        self.admin: Any = None
        # set by the app: the outbound map (basil/outbound.py); a host never seen at the last sweep is a finding
        self.outbound: Any = None
        # set by the app: the opt-in for the one check that sends anything off this PC (package names to OSV)
        self.deps_on: Callable[[], bool] = lambda: True
        self._lock = asyncio.Lock()

    def state(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(STATE_KEY, "") or "{}")
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {}

    def status(self) -> dict[str, Any]:
        s = self.state()
        if not s.get("checked_at"):
            return {"checked_at": None, "summary": "No security sweep yet; Garlic runs one every night.", "checks": [],
                    "findings": [], "new": [], "resolved": []}
        return {k: s.get(k) for k in ("checked_at", "summary", "checks", "findings", "new", "resolved")} | \
            {"deps_checked_at": (s.get("deps") or {}).get("checked_at")}

    # -------------------------------------------------------------- one sweep
    def _local(self, before: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, str] | None]:
        """The checks that read this PC (blocking: run in a thread)."""
        out: list[dict[str, Any]] = []
        port = int(getattr(self.settings, "port", 8765) or 8765)
        windows = self.platform == "win32"

        def safe(fn: Callable[[], Any], cid: str, name: str) -> Any:
            try:
                return fn()
            except Exception as exc:  # noqa: BLE001 - one broken check never sinks the sweep
                log.exception("security check %s failed", cid)
                return [check(cid, name, "unknown", f"This check didn't run ({type(exc).__name__}).")]

        def add(result: Any) -> None:
            out.extend(result if isinstance(result, list) else [result])

        if windows:
            add(safe(lambda: check_exposure(self.run(["netstat", "-ano", "-p", "TCP"], 20)[1] + "\n" +
                                            self.run(["netstat", "-ano", "-p", "TCPv6"], 20)[1], port),
                     "exposure_basil", "Basil on the network"))
            add(safe(lambda: check_tailscale(self.run, port, self.tailscale), "tailscale", "The phone path (Tailscale)"))
        until = None
        try:
            from ..server import QUERY_TOKEN_UNTIL as until  # noqa: N811
        except Exception:  # noqa: BLE001
            until = None
        add(safe(lambda: check_token(str(getattr(self.settings, "api_token", "") or ""), until,
                                     self.clock.now().date()), "token", "The API token"))
        add(safe(lambda: check_knocks(self.knocks, self.clock.now().timestamp()), "knocks", "Wrong-token knocks"))
        items = None
        if windows:
            win: dict[str, Any] = {}  # what WINDOWS_PS read, for the Remote Desktop and admin helper checks too

            def facts() -> list[dict[str, Any]]:
                code, text = self.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_PS], 90)
                try:
                    data = json.loads(text.strip()) if code == 0 and text.strip() else None
                except ValueError:
                    data = None
                if isinstance(data, dict):
                    win.update(data)
                return check_windows(data if isinstance(data, dict) else None, self.clock.now().date())

            add(safe(facts, "windows", "Windows security"))
            add(safe(lambda: check_registry(self.reg, win.get("rdp") if isinstance(win.get("rdp"), dict) else None),
                     "registry", "Windows settings"))
            if self.admin is not None and win:  # without the facts, "the task is gone" would be a guess
                add(safe(lambda: check_admin_helper(self.admin.snapshot(), win.get("admin"), win.get("admin_task"),
                                                    self.clock.now().timestamp()),
                         "admin_helper", "Basil's admin helper"))
                add(safe(lambda: check_console_return(self.admin.snapshot(), win.get("basil_tasks"),
                                                      self.clock.now().timestamp()),
                         "console_return", "Back to the desk screen after Remote Desktop"))
            try:
                items = startup_items(self.reg, self.startup_dirs)
            except Exception:  # noqa: BLE001
                log.exception("reading the startup items failed")
                items = None
            add(check_startup(items, before.get("startup_items") if before.get("checked_at") else None))
        exact = {"Basil's own API token": str(getattr(self.settings, "api_token", "") or ""),
                 "The Home Assistant token": str(getattr(self.settings, "ha_token", "") or "")}
        exact = {k: v for k, v in exact.items() if len(v) >= 16}
        secrets = safe(lambda: scan_secrets(self.root, exact), "secrets", "Secrets in Basil's files")
        add(secrets or check("secrets", "Secrets in Basil's files", "ok", "No keys or tokens pasted into Basil's "
                             "code, docs or HUD."))
        add(safe(lambda: check_logs(self.db), "logs", "Tamper-evident logs"))
        if self.gate_fn is not None:
            add(safe(lambda: check_gate(self.gate_fn()), "gate", "The lock and garage gate"))
        add(safe(lambda: check_skills(getattr(self.settings, "skills_dir", None)), "skills",
                 "Approved skills unchanged"))
        if self.routes_fn is not None:
            from ..doors import check_doors

            add(safe(lambda: check_doors(self.routes_fn(), self.root / "SECURITY.md"), "doors",
                     "Open doors match SECURITY.md"))
        return out, items

    async def _queue_upgrades(self, dep_checks: list[dict[str, Any]]) -> None:
        """Each flagged package with a published fix becomes a queued overnight upgrade (cos/depupgrades.py)."""
        from .depupgrades import UpgradeQueue, flagged_from, plan

        queue = UpgradeQueue(self.db, self.clock)
        for cid, eco in (("deps_python", "PyPI"), ("deps_npm", "npm")):
            c = next((c for c in dep_checks if c.get("id") == cid), None)
            if c is None or c["status"] == "unknown":
                continue
            try:
                unread: set[str] = set()
                jobs = await plan(self.post, eco, flagged_from(c), unread)
                queue.replace(eco, jobs, unread)
            except Exception:  # noqa: BLE001 - planning never sinks the sweep
                log.exception("planning %s upgrades failed", eco)

    async def sweep(self, deps: bool | None = None, force: bool = False) -> dict[str, Any]:
        """Every check, findings marked new or known against the last sweep. Read-only, and free."""
        async with self._lock:
            before = self.state()
            now = self.clock.now()
            ts = now.timestamp()
            if not force and before.get("ts") and ts - float(before["ts"]) < MIN_GAP_S:
                return self.status()
            checks, items = await asyncio.to_thread(self._local, before)
            out_hosts = before.get("outbound_hosts")
            # a state saved before the map counted its coverage saw only aiohttp and httpx: coverage 1
            out_cov = before.get("outbound_coverage", 1 if out_hosts is not None else None)
            if self.outbound is not None:
                from ..outbound import check_outbound

                try:
                    snap = self.outbound.snapshot()
                    checks += check_outbound(snap, out_hosts, out_cov)
                    out_hosts = sorted(r["host"] for r in snap["hosts"] if not r.get("local"))
                    out_cov = snap.get("coverage", out_cov)
                except Exception as exc:  # noqa: BLE001 - one broken check never sinks the sweep
                    log.exception("security check outbound failed")
                    checks.append(check("outbound", "Where Basil connects", "unknown",
                                        f"This check didn't run ({type(exc).__name__})."))
            dep_state = before.get("deps") or {}
            allowed = self.deps_on()
            due = allowed and (deps is True or (deps is None and ts - float(dep_state.get("ts") or 0) >= DEPS_EVERY_S))
            if due:
                dep_checks = await check_deps(self.post, self.root, self.packages)
                if all(c["status"] != "unknown" for c in dep_checks):
                    dep_state = {"ts": ts, "checked_at": now.isoformat(timespec="minutes"), "checks": dep_checks}
                    await self._queue_upgrades(dep_checks)
                else:  # offline: keep last week's answer, and say this one didn't reach the database
                    ran = {c["id"] for c in dep_checks if c["status"] != "unknown"}  # never the same finding twice
                    dep_checks = dep_checks + [c for c in dep_state.get("checks") or []
                                               if c["status"] != "unknown" and c["id"] not in ran]
            elif allowed:
                dep_checks = list(dep_state.get("checks") or [])
            else:
                dep_checks = [check("deps", "Known-vulnerable packages", "info",
                                    "The package vulnerability check is off (Settings, Optional integrations).")]
            checks += dep_checks
            checks.sort(key=lambda c: -LEVELS.get(c["status"], 0))
            findings = [c for c in checks if LEVELS.get(c["status"], 0) >= LEVELS["warn"]]
            keys_now = {f["key"] for f in findings}
            findings += held_over(checks, before.get("findings") or [], keys_now)
            findings.sort(key=lambda c: -LEVELS.get(c["status"], 0))
            known = set(before.get("finding_keys") or [])
            new = [f for f in findings if f["key"] not in known]
            keys = {f["key"] for f in findings}
            resolved = [f for f in (before.get("findings") or []) if f["key"] not in keys and not f.get("once")]
            if findings:
                summary = (f"{len(findings)} finding{'s' if len(findings) != 1 else ''}"
                           f"{f' ({len(new)} new)' if new else ''} in {len(checks)} checks: "
                           + "; ".join(f["name"] for f in findings[:4]))
            else:
                summary = clear_line(checks)
            state = {"ts": ts, "checked_at": now.isoformat(timespec="minutes"), "summary": summary, "checks": checks,
                     "findings": findings, "new": new, "resolved": resolved,
                     "finding_keys": sorted(keys), "deps": dep_state, "outbound_hosts": out_hosts,
                     "outbound_coverage": out_cov,
                     "startup_items": items if items is not None else before.get("startup_items")}
            self.db.set_setting(STATE_KEY, json.dumps(state, default=str))
            return self.status()


# what comes out of the one Windows read: when it fails, none of these ran
WINDOWS_IDS = frozenset({"defender", "firewall", "updates", "rdp", "sac", "uac", "admin_helper", "console_return"})


def held_over(checks: list[dict[str, Any]], before: list[dict[str, Any]], keys: set[str]) -> list[dict[str, Any]]:
    """Last sweep's findings whose check couldn't run tonight: still open, never reported as fixed."""
    unrun = {c["id"] for c in checks if c.get("status") == "unknown"}
    if "windows" in unrun:
        unrun |= WINDOWS_IDS
    return [f for f in before if f.get("id") in unrun and f.get("key") not in keys and not f.get("once")]


def clear_line(checks: list[dict[str, Any]]) -> str:
    """"All clear" only when every check ran; otherwise which ones didn't."""
    missed = [c["name"] for c in checks if c.get("status") == "unknown"]
    if not missed:
        return f"All clear: {len(checks)} checks."
    return f"No problems found, but {len(missed)} of {len(checks)} checks couldn't run: {'; '.join(missed[:4])}."


def findings_text(status: dict[str, Any]) -> str:
    """The sweep, for Garlic: what's new first, then what's still open, then what got fixed."""
    new_keys = {f["key"] for f in status.get("new") or []}
    lines = [f"Tonight's sweep ({status.get('checked_at')}): {status.get('summary')}"]
    for f in status.get("findings") or []:
        tag = f"{f['status'].upper()}, {'new' if f['key'] in new_keys else 'still open'}"
        lines.append(f"- [{tag}] {f['name']}: {f['detail']}" + (f" Fix: {f['fix']}" if f.get("fix") else ""))
    for f in status.get("resolved") or []:
        lines.append(f"- [FIXED since last sweep] {f['name']}")
    return "\n".join(lines)


def quiet_report(status: dict[str, Any]) -> str:
    """Nothing new: the report Garlic files without a model call."""
    checks = len(status.get("checks") or [])
    fixed = [f["name"] for f in status.get("resolved") or []]
    still = [f["name"] for f in status.get("findings") or []]
    missed = any(c.get("status") == "unknown" for c in status.get("checks") or [])
    clear = clear_line(status.get("checks") or []) if missed else \
        f"All clear: {checks} checks, nothing new since the last sweep."
    text = clear if not still else f"Nothing new in {checks} checks. Still open: {'; '.join(still[:4])}."
    if fixed:
        text += f" Fixed since the last sweep: {'; '.join(fixed[:4])}."
    return text


def alert_line(new_bad: list[dict[str, Any]]) -> str:
    first = new_bad[0]
    more = f" (and {len(new_bad) - 1} more on the Team page)" if len(new_bad) > 1 else ""
    return f"Security, from Garlic: {first['detail']}{(' ' + first['fix']) if first.get('fix') else ''}{more}"


def register_security_tools(registry: Any, watch: SecurityWatch) -> None:
    from ..skills.registry import Tool, obj_schema

    async def security_sweep(a: dict[str, Any], c: Any) -> Any:
        if a.get("fresh"):
            out = await watch.sweep(deps=True if a.get("deps") else None)
        else:
            out = watch.status()
        return {**out, "note": "Read-only and free: plain checks of Basil and this PC, no model call. Nothing here "
                "is ever changed by the sweep; fixes are steps for the user (or the overnight builder for packages)."}

    registry.register(Tool(
        "security_sweep",
        "Basil's security sweep (Garlic's job): Basil and Ollama exposed on the Wi-Fi, the Tailscale path (Funnel "
        "off), the API token and wrong-token knocks, Defender, the firewall, UAC, Remote Desktop (off, or tailnet "
        "only with NLA), Smart App Control, Windows updates, new programs that start at sign-in, keys pasted into "
        "Basil's files, the lock gate, Basil's admin helper (every admin change was one the user said yes to; only "
        "administrators can change it), and weekly, Basil's packages against the OSV vulnerability database. "
        "Read-only. fresh=true runs a "
        "new sweep (about ten seconds); otherwise it returns the last one.",
        obj_schema({"fresh": {"type": "boolean", "description": "run a new sweep now"},
                    "deps": {"type": "boolean", "description": "with fresh: re-check packages now, not just weekly"}}),
        security_sweep, category="system"))
