"""Machine vitals for the HUD (CPU, memory) without psutil.

psutil is a compiled extension that Windows Smart App Control can block on this PC, so on Windows this
reads the numbers straight from kernel32 through ctypes (GetSystemTimes, GlobalMemoryStatusEx). A small
sampler keeps the last few minutes so the HUD can draw sparklines.
"""
from __future__ import annotations

import asyncio
import ctypes
import os
import shutil
import sys
import time
from collections import deque
from typing import Any


class _FileTime(ctypes.Structure):
    _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_uint32)]

    def value(self) -> int:
        return (self.high << 32) | self.low


class _MemStatus(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32),
                ("ullTotalPhys", ctypes.c_uint64), ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64),
                ("ullTotalVirtual", ctypes.c_uint64), ("ullAvailVirtual", ctypes.c_uint64),
                ("ullAvailExtendedVirtual", ctypes.c_uint64)]


class _PowerStatus(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", ctypes.c_uint32), ("BatteryFullLifeTime", ctypes.c_uint32)]


def battery() -> dict[str, Any] | None:
    """The laptop's battery (GetSystemPowerStatus, no extra package): percent, plugged in, charging and minutes
    left when Windows knows. None on a machine with no battery, an unknown reading, or off Windows."""
    if sys.platform != "win32":
        return None
    st = _PowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
        return None
    if st.BatteryFlag == 255 or st.BatteryFlag & 128 or st.BatteryLifePercent > 100:
        return None  # 128: no system battery; 255: unknown
    left = None if st.BatteryLifeTime == 0xFFFFFFFF else round(st.BatteryLifeTime / 60)
    return {"percent": int(st.BatteryLifePercent), "plugged": st.ACLineStatus == 1,
            "charging": bool(st.BatteryFlag & 8), "minutes_left": left}


def _cpu_times() -> tuple[int, int] | None:
    """(idle, total) ticks since boot, or None where unsupported."""
    if sys.platform == "win32":
        idle, kernel, user = _FileTime(), _FileTime(), _FileTime()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        return idle.value(), kernel.value() + user.value()  # kernel time includes idle
    try:
        with open("/proc/stat", encoding="ascii") as f:
            parts = [int(x) for x in f.readline().split()[1:]]
        return parts[3] + (parts[4] if len(parts) > 4 else 0), sum(parts)
    except OSError:
        return None


def memory() -> dict[str, float] | None:
    if sys.platform == "win32":
        st = _MemStatus()
        st.dwLength = ctypes.sizeof(_MemStatus)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return None
        total = st.ullTotalPhys / 1024 ** 3
        return {"percent": float(st.dwMemoryLoad), "used_gb": round(total - st.ullAvailPhys / 1024 ** 3, 1),
                "total_gb": round(total, 1)}
    try:
        info = {}
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                key, val = line.split(":", 1)
                info[key] = int(val.split()[0]) / 1024 ** 2
        total, avail = info["MemTotal"], info["MemAvailable"]
        return {"percent": round(100 * (1 - avail / total), 1), "used_gb": round(total - avail, 1),
                "total_gb": round(total, 1)}
    except (OSError, KeyError, ValueError):
        return None


class VitalsSampler:
    """Samples CPU and memory every few seconds and keeps a short history for sparklines."""

    def __init__(self, interval_s: float = 5.0, points: int = 72) -> None:
        self.interval_s = interval_s
        self.cpu: deque[float] = deque(maxlen=points)
        self.mem: deque[float] = deque(maxlen=points)
        self._last = _cpu_times()
        self._task: asyncio.Task[Any] | None = None
        self.started = time.time()

    def sample(self) -> None:
        now = _cpu_times()
        if now is not None and self._last is not None:
            d_idle, d_total = now[0] - self._last[0], now[1] - self._last[1]
            if d_total > 0:
                self.cpu.append(round(max(0.0, min(100.0, 100.0 * (1 - d_idle / d_total))), 1))
        self._last = now
        m = memory()
        if m is not None:
            self.mem.append(m["percent"])

    def snapshot(self, root: str = ".") -> dict[str, Any]:
        disk = shutil.disk_usage(os.path.abspath(root))
        return {"cpu": {"now": self.cpu[-1] if self.cpu else None, "history": list(self.cpu),
                        "cores": os.cpu_count()},
                "memory": {**(memory() or {}), "history": list(self.mem)},
                "disk": {"percent": round(100 * disk.used / disk.total, 1), "free_gb": round(disk.free / 1024 ** 3, 1)},
                "battery": battery(),
                "uptime_min": round((time.time() - self.started) / 60, 1),
                "interval_s": self.interval_s}

    def start(self) -> None:
        async def loop() -> None:
            while True:
                try:
                    self.sample()
                except Exception:  # noqa: BLE001
                    pass
                await asyncio.sleep(self.interval_s)

        self._task = asyncio.get_running_loop().create_task(loop(), name="vitals")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
