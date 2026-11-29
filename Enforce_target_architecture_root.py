import os
import sys
import ctypes
from pathlib import Path
from datetime import datetime

# Enforce Target Architecture Roots
REQUIRED_PATHS = [
    Path(r"B:\PromptEngine"),
]

class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]

def get_bare_metal_memory():
    """Queries Win32 kernel directly via ctypes—zero external dependencies."""
    stat = MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
    
    total_ram_mb = stat.ullTotalPhys / (1024**2)
    avail_ram_mb = stat.ullAvailPhys / (1024**2)
    used_ram_mb = total_ram_mb - avail_ram_mb
    
    # Commit limit & current commit charge (RAM + Pagefile reservation)
    commit_limit_mb = stat.ullTotalPageFile / (1024**2)
    commit_avail_mb = stat.ullAvailPageFile / (1024**2)
    commit_used_mb = commit_limit_mb - commit_avail_mb
    
    return {
        "ram_total_mb": round(total_ram_mb, 1),
        "ram_used_mb": round(used_ram_mb, 1),
        "ram_avail_mb": round(avail_ram_mb, 1),
        "ram_load_pct": stat.dwMemoryLoad,
        "commit_charge_mb": round(commit_used_mb, 1),
        "commit_limit_mb": round(commit_limit_mb, 1)
    }

def audit_storage_and_paths(drive_root="B:\\"):
    """Verifies physical mount state and structural directories."""
    free_bytes = ctypes.c_ulonglong(0)
    total_bytes = ctypes.c_ulonglong(0)
    
    ret = ctypes.windll.kernel32.GetDiskFreeSpaceExW(
        ctypes.c_wchar_p(drive_root),
        None,
        ctypes.pointer(total_bytes),
        ctypes.pointer(free_bytes)
    )
    
    if ret == 0:
        return {"mounted": False, "error": f"Drive {drive_root} unreachable via Win32 API."}
        
    total_gb = total_bytes.value / (1024**3)
    free_gb = free_bytes.value / (1024**3)
    used_gb = total_gb - free_gb
    
    missing = [str(p) for p in REQUIRED_PATHS if not p.exists()]
    
    return {
        "mounted": True,
        "total_gb": round(total_gb, 2),
        "used_gb": round(used_gb, 3),
        "free_gb": round(free_gb, 2),
        "cwd": os.getcwd(),
        "missing_critical_paths": missing
    }

if __name__ == "__main__":
    try:
        mem = get_bare_metal_memory()
        disk = audit_storage_and_paths("B:\\")
        
        print(f"=== BARE-METAL TELEMETRY AUDIT [{datetime.now().isoformat()}] ===")
        print(f"Working Dir    : {disk.get('cwd')}")
        print(f"Physical RAM   : {mem['ram_used_mb']} MB / {mem['ram_total_mb']} MB ({mem['ram_load_pct']}%)")
        print(f"Commit Charge  : {mem['commit_charge_mb']} MB / {mem['commit_limit_mb']} MB (Virtual + Physical Reservation)")
        if disk["mounted"]:
            print(f"Volume B:\\     : {disk['used_gb']} GB used / {disk['total_gb']} GB total")
            if disk["missing_critical_paths"]:
                print(f"[FAULT] Missing Structural Paths: {disk['missing_critical_paths']}")
            else:
                print("[OK] All target B:\\ structural directories verified.")
        else:
            print(f"[CRITICAL] {disk['error']}")
            
    except Exception as e:
        # 1% Bottom Floor: Hold console open on unhandled fault
        print(f"\n[ARBITER HALT] Unhandled exception trapped: {e}", file=sys.stderr)
        input("Press Enter to release thread...")