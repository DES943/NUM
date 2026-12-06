"""Mémoire de la machine et du processus, sans dépendance native (pas de
psutil) : ctypes sous Windows, /proc sous Linux (le Pi), sysctl/resource
sous macOS. Chaque fonction renvoie None si elle ne sait pas."""

import os
import sys

MB = 1024 * 1024


def _windows_memory_status():
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    status = MemoryStatus()
    status.dwLength = ctypes.sizeof(MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return status


def _proc_meminfo():
    values = {}
    with open("/proc/meminfo") as f:
        for line in f:
            key, _, rest = line.partition(":")
            parts = rest.split()
            if parts:
                values[key] = int(parts[0]) * 1024
    return values


def total_memory():
    """Mémoire physique de la machine (octets)."""
    try:
        if sys.platform == "win32":
            status = _windows_memory_status()
            return status.ullTotalPhys if status else None
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, AttributeError):
        return None


def available_memory():
    """Mémoire encore disponible (octets) ; sous macOS, faute de mieux, la
    moitié de la mémoire physique."""
    try:
        if sys.platform == "win32":
            status = _windows_memory_status()
            return status.ullAvailPhys if status else None
        if os.path.exists("/proc/meminfo"):
            info = _proc_meminfo()
            return info.get("MemAvailable", info.get("MemFree"))
        total = total_memory()
        return total // 2 if total else None
    except (OSError, ValueError, AttributeError):
        return None


def process_memory():
    """Mémoire utilisée par ce processus (octets) : ensemble de travail sous
    Windows, VmRSS sous Linux, pic (ru_maxrss) sous macOS."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            counters = Counters()
            counters.cb = ctypes.sizeof(Counters)
            process = ctypes.windll.kernel32.GetCurrentProcess()
            if not ctypes.windll.psapi.GetProcessMemoryInfo(process, ctypes.byref(counters), counters.cb):
                return None
            return counters.WorkingSetSize
        if os.path.exists("/proc/self/status"):
            with open("/proc/self/status") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        return int(line.split()[1]) * 1024
            return None
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak if sys.platform == "darwin" else peak * 1024
    except (OSError, ValueError, AttributeError, ImportError):
        return None


def default_cache_mb(limit_mb: int = 200) -> int:
    """Cache des vidéos converties : 200 Mo au plus, et pas plus du quart de
    la mémoire disponible (Pi Zero 2 W : 512 Mo en tout), 16 Mo au moins."""
    available = available_memory()
    if not available:
        return limit_mb
    return max(16, min(limit_mb, int(available / MB / 4)))
