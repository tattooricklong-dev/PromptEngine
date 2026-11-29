#!/usr/bin/env python3
"""
MODULE: iron_prompt_engine.telemetry
PURPOSE: Native Win32 hardware and process vitals monitoring.
COMPLIANCE: Zero external pip dependencies. Ctypes and standard library only.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime
import os
from pathlib import Path
import shutil
import subprocess
import time
from typing import Any, Dict, Optional


def get_system_drive_root() -> str:
    """Returns dynamic system root (e.g., 'C:\\') across Windows installations."""
    drive = os.environ.get("SystemDrive", "C:")
    return f"{drive}\\" if not drive.endswith("\\") else drive


def get_default_workspace() -> Path:
    """Resolves active working directory or PROMPT_ENGINE_HOME."""
    if "PROMPT_ENGINE_HOME" in os.environ:
        return Path(os.environ["PROMPT_ENGINE_HOME"])
    return Path.cwd()


class FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", wintypes.DWORD),
        ("dwHighDateTime", wintypes.DWORD),
    ]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class PROCESSENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_char * 260),
    ]


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


class SysStalkerTelemetry:
    """
    Bare-metal Win32 resource telemetry sensor.
    Uses native Windows kernel32 calls and standard library shutil (no psutil required).
    """

    def __init__(self, target_drive: str | None = None) -> None:
        self.target_drive = target_drive if target_drive is not None else get_system_drive_root()
        self._kernel32 = ctypes.windll.kernel32 if os.name == "nt" else None
        self._psapi = ctypes.windll.psapi if os.name == "nt" else None
        self._prev_idle = FILETIME()
        self._prev_kernel = FILETIME()
        self._prev_user = FILETIME()
        self._has_prev_cpu = False

    def _sample_cpu_load(self) -> float:
        """Sample instantaneous CPU load using Win32 GetSystemTimes."""
        if not self._kernel32:
            return 0.0

        def _to_int(ft: FILETIME) -> int:
            return (ft.dwHighDateTime << 32) + ft.dwLowDateTime

        curr_idle = FILETIME()
        curr_kernel = FILETIME()
        curr_user = FILETIME()

        if not self._kernel32.GetSystemTimes(
            ctypes.byref(curr_idle), ctypes.byref(curr_kernel), ctypes.byref(curr_user)
        ):
            return 0.0

        if not self._has_prev_cpu:
            self._prev_idle = curr_idle
            self._prev_kernel = curr_kernel
            self._prev_user = curr_user
            self._has_prev_cpu = True
            time.sleep(0.05)
            self._kernel32.GetSystemTimes(
                ctypes.byref(curr_idle), ctypes.byref(curr_kernel), ctypes.byref(curr_user)
            )

        idle_delta = _to_int(curr_idle) - _to_int(self._prev_idle)
        kernel_delta = _to_int(curr_kernel) - _to_int(self._prev_kernel)
        user_delta = _to_int(curr_user) - _to_int(self._prev_user)

        self._prev_idle = curr_idle
        self._prev_kernel = curr_kernel
        self._prev_user = curr_user

        total_sys = kernel_delta + user_delta
        if total_sys <= 0:
            return 0.0
        pct = ((total_sys - idle_delta) / total_sys) * 100.0
        return round(max(0.0, min(100.0, pct)), 1)

    def _sample_memory(self) -> Dict[str, float]:
        """Sample physical and pagefile memory via GlobalMemoryStatusEx."""
        if not self._kernel32:
            return {"used_percent": 0.0, "total_mb": 0.0, "available_mb": 0.0, "used_mb": 0.0}

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if self._kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            total_mb = stat.ullTotalPhys / (1024**2)
            avail_mb = stat.ullAvailPhys / (1024**2)
            used_mb = total_mb - avail_mb
            total_page_mb = stat.ullTotalPageFile / (1024**2)
            avail_page_mb = stat.ullAvailPageFile / (1024**2)
            used_page_mb = total_page_mb - avail_page_mb
            return {
                "used_percent": float(stat.dwMemoryLoad),
                "total_mb": round(total_mb, 1),
                "available_mb": round(avail_mb, 1),
                "used_mb": round(used_mb, 1),
                "pagefile_total_mb": round(total_page_mb, 1),
                "pagefile_used_mb": round(used_page_mb, 1),
                "pagefile_used_pct": round((used_page_mb / total_page_mb) * 100.0, 1) if total_page_mb > 0 else 0.0,
            }
        return {
            "used_percent": 0.0,
            "total_mb": 0.0,
            "available_mb": 0.0,
            "used_mb": 0.0,
            "pagefile_total_mb": 0.0,
            "pagefile_used_mb": 0.0,
            "pagefile_used_pct": 0.0,
        }

    def _sample_gpu(self) -> Dict[str, Any]:
        """Sample GPU load, VRAM, and temperature using nvidia-smi."""
        gpu_info: Dict[str, Any] = {
            "available": False,
            "name": "N/A",
            "util_percent": 0.0,
            "vram_used_mb": 0.0,
            "vram_total_mb": 0.0,
            "vram_percent": 0.0,
            "temp_c": 0,
            "power_w": 0.0,
        }
        try:
            CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
            cmd = [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
                "--format=csv,noheader,nounits",
            ]
            res = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=1.0,
                creationflags=CREATE_NO_WINDOW,
            )
            if res.returncode == 0 and res.stdout.strip():
                parts = [x.strip() for x in res.stdout.strip().split(",")]
                if len(parts) >= 6:
                    used_vram = float(parts[2])
                    total_vram = float(parts[3])
                    gpu_info.update({
                        "available": True,
                        "name": parts[0],
                        "util_percent": float(parts[1]),
                        "vram_used_mb": used_vram,
                        "vram_total_mb": total_vram,
                        "vram_percent": round((used_vram / total_vram) * 100.0, 1) if total_vram > 0 else 0.0,
                        "temp_c": int(parts[4]),
                        "power_w": float(parts[5]) if parts[5] != "[N/A]" else 0.0,
                    })
        except Exception:
            pass
        return gpu_info

    def _sample_top_processes(self, limit: int = 5) -> list[Dict[str, Any]]:
        """Identify top working-set memory consumers using Toolhelp32 & PSAPI."""
        if not self._kernel32 or not self._psapi:
            return []

        TH32CS_SNAPPROCESS = 0x00000002
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        PROCESS_VM_READ = 0x0010

        h_snap = self._kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not h_snap or h_snap == -1:
            return []

        procs: list[Dict[str, Any]] = []
        entry = PROCESSENTRY32()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32)

        try:
            if self._kernel32.Process32First(h_snap, ctypes.byref(entry)):
                while True:
                    pid = int(entry.th32ProcessID)
                    if pid > 4:
                        exe_name = entry.szExeFile.decode("ascii", errors="ignore")
                        h_proc = self._kernel32.OpenProcess(
                            PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid
                        )
                        if not h_proc:
                            h_proc = self._kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)

                        if h_proc:
                            try:
                                pmc = PROCESS_MEMORY_COUNTERS()
                                pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
                                if self._psapi.GetProcessMemoryInfo(h_proc, ctypes.byref(pmc), ctypes.sizeof(pmc)):
                                    rss_mb = round(pmc.WorkingSetSize / (1024 * 1024), 1)
                                    if rss_mb > 10.0:
                                        procs.append({
                                            "name": exe_name,
                                            "pid": pid,
                                            "working_set_mb": rss_mb,
                                        })
                            finally:
                                self._kernel32.CloseHandle(h_proc)

                    if not self._kernel32.Process32Next(h_snap, ctypes.byref(entry)):
                        break
        finally:
            self._kernel32.CloseHandle(h_snap)

        return sorted(procs, key=lambda p: p["working_set_mb"], reverse=True)[:limit]

    def poll_vitals(self) -> Dict[str, Any]:
        """Polls cold hardware reality without abstraction."""
        cpu_pct = self._sample_cpu_load()
        mem = self._sample_memory()
        gpu = self._sample_gpu()
        top_procs = self._sample_top_processes(limit=5)

        disk_usage: Optional[Dict[str, Any]] = None
        if os.path.exists(self.target_drive):
            try:
                usage = shutil.disk_usage(self.target_drive)
                used_pct = round((usage.used / usage.total) * 100.0, 1) if usage.total > 0 else 0.0
                disk_usage = {
                    "total_gb": round(usage.total / (1024**3), 2),
                    "used_gb": round(usage.used / (1024**3), 2),
                    "free_gb": round(usage.free / (1024**3), 2),
                    "percent": used_pct,
                }
            except Exception:
                disk_usage = None

        return {
            "timestamp": datetime.now().isoformat(),
            "cpu_percent": cpu_pct,
            "ram_used_percent": mem["used_percent"],
            "ram_total_mb": mem["total_mb"],
            "ram_available_mb": mem["available_mb"],
            "pagefile_used_mb": mem["pagefile_used_mb"],
            "pagefile_total_mb": mem["pagefile_total_mb"],
            "gpu": gpu,
            "top_memory_consumers": top_procs,
            "target_drive": self.target_drive,
            "drive_stats": disk_usage,
        }
