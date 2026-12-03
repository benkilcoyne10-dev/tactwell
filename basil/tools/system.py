"""System resource monitoring (psutil when installed, standard-library fallback otherwise)."""
from __future__ import annotations

import os
import platform
import shutil
import time
from typing import Any

from ..skills.registry import Tool, ToolContext, ToolRegistry, obj_schema

_START = time.time()


def system_status(top: int = 5) -> dict[str, Any]:
    info: dict[str, Any] = {"platform": f"{platform.system()} {platform.release()}",
                            "python": platform.python_version(),
                            "basil_uptime_min": round((time.time() - _START) / 60, 1)}
    try:
        import psutil  # type: ignore[import-not-found]
    except ImportError:
        psutil = None
    disk_root = os.path.abspath(os.sep)
    if psutil is not None:
        vm = psutil.virtual_memory()
        info.update(
            cpu_percent=psutil.cpu_percent(interval=0.2),
            cpu_count=psutil.cpu_count(),
            memory={"percent": vm.percent, "used_gb": round(vm.used / 2**30, 2), "total_gb": round(vm.total / 2**30, 2)},
            boot_uptime_h=round((time.time() - psutil.boot_time()) / 3600, 1),
        )
        disk = psutil.disk_usage(disk_root)
        info["disk"] = {"percent": disk.percent, "free_gb": round(disk.free / 2**30, 1)}
        battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        if battery is not None:
            info["battery"] = {"percent": round(battery.percent), "plugged_in": battery.power_plugged}
        procs = []
        for proc in psutil.process_iter(["name", "memory_percent", "cpu_percent"]):
            try:
                procs.append({"name": proc.info["name"], "memory_percent": round(proc.info["memory_percent"] or 0, 1),
                              "cpu_percent": proc.info["cpu_percent"] or 0})
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        procs.sort(key=lambda p: p["memory_percent"], reverse=True)
        info["top_processes"] = procs[:top]
    else:
        disk = shutil.disk_usage(disk_root)
        info["disk"] = {"percent": round(disk.used / disk.total * 100, 1), "free_gb": round(disk.free / 2**30, 1)}
        if hasattr(os, "getloadavg"):
            info["load_average"] = [round(x, 2) for x in os.getloadavg()]
        info["cpu_count"] = os.cpu_count()
        info["note"] = "Install psutil for CPU, memory and process details."
    warnings = []
    if info["disk"]["percent"] >= 90:
        warnings.append("Disk is over 90% full.")
    if isinstance(info.get("memory"), dict) and info["memory"]["percent"] >= 90:
        warnings.append("Memory is over 90% used.")
    if isinstance(info.get("battery"), dict) and info["battery"]["percent"] <= 15 and not info["battery"]["plugged_in"]:
        warnings.append("Battery is low.")
    info["warnings"] = warnings
    return info


def register_system_tools(registry: ToolRegistry) -> None:
    async def handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
        import asyncio

        return await asyncio.to_thread(system_status, int(args.get("top", 5)))

    registry.register(Tool(
        "system_status", "CPU, memory, disk, battery, uptime and the heaviest processes on this computer.",
        obj_schema({"top": {"type": "integer", "minimum": 0, "maximum": 20}}), handler, category="system"))
